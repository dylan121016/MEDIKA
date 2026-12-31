package com.medika.phone;

import android.annotation.TargetApi;
import android.content.Context;
import android.health.connect.GetMedicalDataSourcesRequest;
import android.health.connect.HealthConnectException;
import android.health.connect.HealthConnectManager;
import android.health.connect.ReadMedicalResourcesInitialRequest;
import android.health.connect.ReadMedicalResourcesPageRequest;
import android.health.connect.ReadMedicalResourcesRequest;
import android.health.connect.ReadMedicalResourcesResponse;
import android.health.connect.datatypes.FhirResource;
import android.health.connect.datatypes.MedicalDataSource;
import android.health.connect.datatypes.MedicalResource;
import android.os.OutcomeReceiver;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.Executor;
import java.util.function.BooleanSupplier;
import java.util.function.Consumer;

/** Isolate newer platform types so the offline path can load on Android 8. */
@TargetApi(36)
final class HealthBridge {
    static final String FAILED = "Health Connect couldn’t finish reading. Check lab access in Health Connect, or open a FHIR file.";
    private static final int LAB = MedicalResource.MEDICAL_RESOURCE_TYPE_LABORATORY_RESULTS;

    private final HealthConnectManager manager;
    private final Executor worker;
    private final BooleanSupplier active;
    private final Consumer<String> problem;

    HealthBridge(Context context, Executor worker, BooleanSupplier active, Consumer<String> problem) {
        manager = context.getSystemService(HealthConnectManager.class);
        this.worker = worker;
        this.active = active;
        this.problem = problem;
    }

    void sources(Consumer<List<Source>> callback) {
        if (manager == null) {
            problem.accept(FAILED);
            return;
        }
        manager.getMedicalDataSources(new GetMedicalDataSourcesRequest.Builder().build(), worker,
                new OutcomeReceiver<List<MedicalDataSource>, HealthConnectException>() {
            @Override public void onResult(List<MedicalDataSource> response) {
                if (!active.getAsBoolean()) return;
                try {
                    List<Source> sources = new ArrayList<>();
                    for (MedicalDataSource source : response) {
                        if (source.getFhirVersion().getMajor() == 4) {
                            sources.add(new Source(source.getId(), source.getDisplayName(), source.getPackageName()));
                        }
                    }
                    if (sources.isEmpty()) problem.accept("No compatible sources were shared. Check your connected providers or choose a file.");
                    else callback.accept(sources);
                } catch (RuntimeException | LinkageError ignored) {
                    problem.accept(FAILED);
                }
            }
            @Override public void onError(HealthConnectException error) { problem.accept(FAILED); }
        });
    }

    void results(Source source, Library library, Consumer<Results> callback) {
        read(source, new LabImport(library), null, callback);
    }

    private void read(Source source, LabImport batch, String token, Consumer<Results> callback) {
        if (!active.getAsBoolean()) return;
        ReadMedicalResourcesRequest request = token == null
                ? new ReadMedicalResourcesInitialRequest.Builder(LAB).addDataSourceId(source.id).setPageSize(50).build()
                : new ReadMedicalResourcesPageRequest.Builder(token).setPageSize(50).build();
        manager.readMedicalResources(request, worker,
                new OutcomeReceiver<ReadMedicalResourcesResponse, HealthConnectException>() {
            @Override public void onResult(ReadMedicalResourcesResponse response) {
                if (!active.getAsBoolean()) return;
                try {
                    for (MedicalResource row : response.getMedicalResources()) {
                        if (!active.getAsBoolean()) return;
                        accept(source.id, row, batch);
                    }
                    String next = response.getNextPageToken();
                    batch.page(next, response.getRemainingCount());
                    if (next == null) callback.accept(batch.finish(source.title));
                    else read(source, batch, next, callback);
                } catch (Document.Problem e) {
                    problem.accept(e.getMessage());
                } catch (RuntimeException | LinkageError ignored) {
                    problem.accept(FAILED);
                }
            }
            @Override public void onError(HealthConnectException error) { problem.accept(FAILED); }
        });
    }

    static void accept(String sourceId, MedicalResource resource, LabImport batch) throws Document.Problem {
        if (resource.getType() != LAB || resource.getFhirVersion().getMajor() != 4 ||
                !sourceId.equals(resource.getDataSourceId()) ||
                resource.getFhirResource().getType() != FhirResource.FHIR_RESOURCE_TYPE_OBSERVATION) {
            throw new Document.Problem("The result doesn’t match the selected lab source. Check the original report.");
        }
        batch.health(resource.getFhirResource().getData());
    }
}
