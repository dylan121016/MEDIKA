// Read only what was selected, only after an explicit tap. No queries are
// registered for background delivery. Nothing here writes to Apple Health.
import Foundation
import HealthKit

actor HealthReader {
    enum Problem: Error { case unavailable, noTypes, authorization, tooMany }

    private let store = HKHealthStore()
    private let limit = HealthSnapshot.maxReadings
    private let systolic = HKQuantityType(.bloodPressureSystolic)
    private let diastolic = HKQuantityType(.bloodPressureDiastolic)
    private let sleep = HKCategoryType(.sleepAnalysis)
    private let lab = HKClinicalType(.labResultRecord)

    private struct Measure {
        let type: HKQuantityType
        let unit: HKUnit
        let sum: Bool
        let scale: Double
        let factor: Double

        init(_ id: HKQuantityTypeIdentifier, _ unit: HKUnit, sum: Bool = false, scale: Double = 100, factor: Double = 1) {
            self.type = HKQuantityType(id)
            self.unit = unit
            self.sum = sum
            self.scale = scale
            self.factor = factor
        }

        func value(_ quantity: HKQuantity) -> Double {
            (quantity.doubleValue(for: unit) * scale * factor).rounded() / scale
        }
    }

    private func measure(_ kind: HealthMeasure) -> Measure? {
        let perMinute = HKUnit.count().unitDivided(by: .minute())
        switch kind {
        case .restingHeartRate: return Measure(.restingHeartRate, perMinute)
        case .weight: return Measure(.bodyMass, .gramUnit(with: .kilo), scale: 1000)
        case .steps: return Measure(.stepCount, .count(), sum: true, scale: 1)
        case .exerciseMinutes: return Measure(.appleExerciseTime, .minute(), sum: true)
        case .walkingDistance: return Measure(.distanceWalkingRunning, .meterUnit(with: .kilo), sum: true, scale: 1000)
        case .oxygenSaturation: return Measure(.oxygenSaturation, .percent(), factor: 100)
        case .respiratoryRate: return Measure(.respiratoryRate, perMinute)
        case .heartRateVariability: return Measure(.heartRateVariabilitySDNN, .secondUnit(with: .milli))
        case .bloodGlucose: return Measure(.bloodGlucose, HKUnit(from: "mg/dL"))
        case .lab, .bloodPressure, .sleep: return nil
        }
    }

    func read(_ selection: Set<HealthMeasure>, days: Int) async throws -> ReadingBatch {
        guard HKHealthStore.isHealthDataAvailable() else { throw Problem.unavailable }
        var types: Set<HKObjectType> = []
        var batch = ReadingBatch()
        let wanted = HealthMeasure.allCases.filter { selection.contains($0) }
        for kind in wanted {
            switch kind {
            case .lab:
                if store.supportsHealthRecords() { types.insert(lab) }
                else { batch.notes.append("Health Records isn’t available here. You can import a lab report directly on your Mac.") }
            case .bloodPressure:
                // Correlations themselves cannot be requested as authorization types.
                types.insert(systolic)
                types.insert(diastolic)
            case .sleep: types.insert(sleep)
            default:
                if let descriptor = measure(kind) { types.insert(descriptor.type) }
            }
        }
        guard !types.isEmpty else {
            if !batch.notes.isEmpty { return batch }
            throw Problem.noTypes
        }
        do { try await store.requestAuthorization(toShare: [], read: types) }
        catch { throw Problem.authorization }
        let window = ReadingWindow(days: days)
        let period = HKQuery.predicateForSamples(withStart: window.start, end: window.end, options: .strictStartDate)
        for kind in wanted {
            try Task.checkCancellation()
            do {
                let result: [HealthReading]
                switch kind {
                case .lab:
                    guard types.contains(lab) else { continue }
                    let observations = try await labs(period)
                    if observations.skipped > 0 {
                        batch.notes.append("Lab results · \(observations.skipped) records had no supported final values. Check the original reports in Health.")
                    }
                    result = observations.rows
                case .sleep:
                    result = try await nights(window)
                case .bloodPressure:
                    result = try await pressures(window, period)
                default:
                    guard let descriptor = measure(kind) else { continue }
                    result = try await quantities(kind, descriptor, window, period)
                }
                batch.include(result, for: kind)
            } catch Problem.tooMany {
                batch.notes.append("\(kind.title) · Too many readings to load together. Choose a shorter period.")
            } catch {
                batch.notes.append("\(kind.title) · Couldn’t read this category. Check Health access and try again.")
            }
        }
        return batch
    }

    private func labs(_ period: NSPredicate) async throws -> (rows: [HealthReading], skipped: Int) {
        let query = HKSampleQueryDescriptor(predicates: [.clinicalRecord(type: lab, predicate: period)],
                                            sortDescriptors: [], limit: limit + 1)
        let records = try await query.result(for: store)
        guard records.count <= limit else { throw Problem.tooMany }
        var rows: [HealthReading] = [], skipped = 0
        for record in records {
            try Task.checkCancellation()
            guard let data = record.fhirResource?.data else { skipped += 1; continue }
            let values = LabObservation.decode(data)
            if values.isEmpty { skipped += 1 }
            guard rows.count + values.count <= limit else { throw Problem.tooMany }
            rows += values
        }
        return (rows, skipped)
    }

    private func pressures(_ window: ReadingWindow, _ period: NSPredicate) async throws -> [HealthReading] {
        let query = HKSampleQueryDescriptor(
            predicates: [.correlation(type: HKCorrelationType(.bloodPressure), predicate: period)],
            sortDescriptors: [], limit: limit + 1
        )
        let pairs = try await query.result(for: store)
        guard pairs.count <= limit else { throw Problem.tooMany }
        return pairs.compactMap { pair in
            guard let top = pair.objects(for: systolic).first as? HKQuantitySample,
                  let bottom = pair.objects(for: diastolic).first as? HKQuantitySample else { return nil }
            return HealthReading(kind: .bloodPressure, date: window.instant(pair.startDate),
                                 value: top.quantity.doubleValue(for: .millimeterOfMercury()),
                                 diastolic: bottom.quantity.doubleValue(for: .millimeterOfMercury()))
        }
    }

    private func nights(_ window: ReadingWindow) async throws -> [HealthReading] {
        let period = HKQuery.predicateForSamples(withStart: window.firstEvening, end: window.end)
        let query = HKSampleQueryDescriptor(predicates: [.categorySample(type: sleep, predicate: period)],
                                            sortDescriptors: [], limit: 100_001)
        let samples = try await query.result(for: store)
        guard samples.count <= 100_000 else { throw Problem.tooMany }
        let accepted = HKCategoryValueSleepAnalysis.allAsleepValues
        let intervals: [DateInterval] = samples.compactMap { sample in
            guard let type = HKCategoryValueSleepAnalysis(rawValue: sample.value), accepted.contains(type),
                  sample.startDate < sample.endDate else { return nil }
            return DateInterval(start: sample.startDate, end: sample.endDate)
        }
        return window.nights(intervals)
    }

    private func quantities(_ kind: HealthMeasure, _ descriptor: Measure, _ window: ReadingWindow,
                            _ period: NSPredicate) async throws -> [HealthReading] {
        let predicate = HKSamplePredicate.quantitySample(type: descriptor.type, predicate: period)
        if !kind.isDaily {
            let query = HKSampleQueryDescriptor(predicates: [predicate], sortDescriptors: [], limit: limit + 1)
            let samples = try await query.result(for: store)
            guard samples.count <= limit else { throw Problem.tooMany }
            return samples.map {
                HealthReading(kind: kind, date: window.instant($0.startDate), value: descriptor.value($0.quantity))
            }
        }
        // Ask HealthKit to merge sources. Summing raw samples from both a
        // Watch and a phone would count the same activity more than once.
        let query = HKStatisticsCollectionQueryDescriptor(
            predicate: predicate, options: descriptor.sum ? .cumulativeSum : .discreteAverage,
            anchorDate: window.start, intervalComponents: DateComponents(day: 1)
        )
        let series = try await query.result(for: store)
        return series.statistics().compactMap { interval in
            guard interval.startDate >= window.start, interval.startDate <= window.end,
                  let amount = descriptor.sum ? interval.sumQuantity() : interval.averageQuantity() else { return nil }
            return HealthReading(kind: kind, date: window.day(interval.startDate), value: descriptor.value(amount))
        }
    }
}
