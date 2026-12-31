package com.medika.phone;

import android.content.Context;
import android.content.ContextWrapper;
import android.health.connect.GetMedicalDataSourcesRequest;
import android.health.connect.HealthConnectException;
import android.health.connect.HealthConnectManager;
import android.health.connect.ReadMedicalResourcesInitialRequest;
import android.health.connect.ReadMedicalResourcesPageRequest;
import android.health.connect.ReadMedicalResourcesRequest;
import android.health.connect.ReadMedicalResourcesResponse;
import android.health.connect.datatypes.FhirResource;
import android.health.connect.datatypes.FhirVersion;
import android.health.connect.datatypes.MedicalDataSource;
import android.health.connect.datatypes.MedicalResource;
import android.net.Uri;
import android.os.OutcomeReceiver;

import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.Implementation;
import org.robolectric.annotation.Implements;
import org.robolectric.shadow.api.Shadow;

import java.util.List;
import java.util.Set;
import java.util.concurrent.Executor;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;

import static android.health.connect.datatypes.MedicalResource.MEDICAL_RESOURCE_TYPE_LABORATORY_RESULTS;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 36, shadows = HealthBridgeTest.Provider.class)
public class HealthBridgeTest {
    static final String SOURCE = "5964b00a-d38b-4f10-869e-40f6e741b876";
    static final String OTHER = "345e66ce-92d2-4a86-a63a-deb48806c998";
    static final int LAB = MEDICAL_RESOURCE_TYPE_LABORATORY_RESULTS;

    @Implements(HealthConnectManager.class)
    public static class Provider {
        static boolean wrongSource, revoked, differentPatient;
        static int count;

        @Implementation protected void getMedicalDataSources(GetMedicalDataSourcesRequest request, Executor executor,
                OutcomeReceiver<List<MedicalDataSource>, HealthConnectException> receiver) {
            executor.execute(() -> receiver.onResult(List.of(
                    new MedicalDataSource.Builder(SOURCE, "org.example.clinic", Uri.parse("https://clinic.invalid/"),
                            "Sample Clinic", FhirVersion.parseFhirVersion("4.0.1")).build())));
        }

        @Implementation protected void readMedicalResources(ReadMedicalResourcesRequest request, Executor executor,
                OutcomeReceiver<ReadMedicalResourcesResponse, HealthConnectException> receiver) {
            count++;
            assertEquals(50, request.getPageSize());
            if (request instanceof ReadMedicalResourcesInitialRequest first) {
                assertEquals(Set.of(SOURCE), first.getDataSourceIds());
                assertEquals(LAB, first.getMedicalResourceType());
                send(executor, receiver, SOURCE, "lab1", LabImportTest.FIRST, "next", 1);
            } else {
                if (revoked) throw new SecurityException("No longer shared");
                assertEquals("next", ((ReadMedicalResourcesPageRequest) request).getPageToken());
                send(executor, receiver, wrongSource ? OTHER : SOURCE, "lab2",
                        differentPatient ? LabImportTest.SECOND.replace("p1", "p2") : LabImportTest.SECOND, null, 0);
            }
        }

        private void send(Executor executor, OutcomeReceiver<ReadMedicalResourcesResponse, HealthConnectException> receiver,
                          String sourceId, String id, String data, String token, int remaining) {
            FhirResource obs = new FhirResource.Builder(FhirResource.FHIR_RESOURCE_TYPE_OBSERVATION, id, data).build();
            MedicalResource row = new MedicalResource.Builder(LAB, sourceId, FhirVersion.parseFhirVersion("4.0.1"), obs).build();
            executor.execute(() -> receiver.onResult(new ReadMedicalResourcesResponse(List.of(row), token, remaining)));
        }
    }

    private final AtomicReference<Results> result = new AtomicReference<>();
    private final AtomicReference<String> problem = new AtomicReference<>();
    private final AtomicBoolean active = new AtomicBoolean(true);
    private HealthBridge bridge;
    private Source chosen;

    @Before public void prepare() throws Exception {
        LabImportTest.load();
        Provider.count = 0;
        Provider.wrongSource = Provider.revoked = Provider.differentPatient = false;
        Object manager = Shadow.newInstanceOf(HealthConnectManager.class);
        Context context = new ContextWrapper(RuntimeEnvironment.getApplication()) {
            @Override public Object getSystemService(String name) { return manager; }
        };
        bridge = new HealthBridge(context, Runnable::run, active::get, problem::set);
        AtomicReference<List<Source>> sources = new AtomicReference<>();
        bridge.sources(sources::set);
        assertNull(problem.get());
        assertEquals(1, sources.get().size());
        chosen = sources.get().get(0);
        assertEquals(SOURCE, chosen.id);
        assertEquals("Sample Clinic", chosen.title);
        assertEquals(0, Provider.count);
    }

    @Test public void readsAllPagesFromOneSelectedSource() {
        bridge.results(chosen, LabImportTest.library, result::set);
        assertNull(problem.get());
        assertEquals(2, Provider.count);
        assertEquals(2, result.get().readings.size());
        assertEquals("Sample Clinic", result.get().source);
    }

    @Test public void neverDeliversPartialResultsAfterRevocation() {
        Provider.revoked = true;
        bridge.results(chosen, LabImportTest.library, result::set);
        assertNull(result.get());
        assertEquals(HealthBridge.FAILED, problem.get());
    }

    @Test public void refusesAnotherSourceOnLaterPages() {
        Provider.wrongSource = true;
        bridge.results(chosen, LabImportTest.library, result::set);
        assertNull(result.get());
        assertTrue(problem.get().contains("selected lab source"));
    }

    @Test public void refusesAnotherPatientOnLaterPages() {
        Provider.differentPatient = true;
        bridge.results(chosen, LabImportTest.library, result::set);
        assertNull(result.get());
        assertTrue(problem.get().contains("one patient"));
    }

    @Test public void clearsRequestsWhenBackgrounded() {
        active.set(false);
        bridge.results(chosen, LabImportTest.library, result::set);
        assertEquals(0, Provider.count);
        assertNull(result.get());
        assertNull(problem.get());
    }
}
