package ai.greenmountainsystems.healthsync.testwriter;

import android.app.Activity;
import android.health.connect.HealthConnectException;
import android.health.connect.HealthConnectManager;
import android.health.connect.InsertRecordsResponse;
import android.health.connect.datatypes.BloodPressureRecord;
import android.health.connect.datatypes.Metadata;
import android.health.connect.datatypes.Record;
import android.health.connect.datatypes.RestingHeartRateRecord;
import android.health.connect.datatypes.StepsRecord;
import android.health.connect.datatypes.WeightRecord;
import android.health.connect.datatypes.units.Mass;
import android.health.connect.datatypes.units.Pressure;
import android.os.Bundle;
import android.os.OutcomeReceiver;
import android.util.Log;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;

/**
 * Adds made-up records to Health Connect with Android's own API, and says WROTE or FAILED in the
 * log. Started with --ei steps N. The first run (4321 steps) also adds a weight, a blood pressure
 * and a resting heart rate. signed_in_test.py knows these numbers.
 */
public class WriterActivity extends Activity {
    private static final String TAG = "HealthWriter";

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        int steps = getIntent().getIntExtra("steps", 0);
        if (steps <= 0) {
            finish();
            return;
        }
        Metadata meta = new Metadata.Builder().build();
        Instant now = Instant.now();
        List<Record> records = new ArrayList<>();
        if (steps == 4321) {
            Instant before = now.minus(Duration.ofHours(3));
            records.add(new StepsRecord.Builder(meta, before, before.plus(Duration.ofHours(1)), steps).build());
            records.add(new WeightRecord.Builder(meta, before, Mass.fromGrams(80000)).build());
            records.add(new BloodPressureRecord.Builder(
                    meta,
                    before,
                    BloodPressureRecord.BloodPressureMeasurementLocation.BLOOD_PRESSURE_MEASUREMENT_LOCATION_UNKNOWN,
                    Pressure.fromMillimetersOfMercury(121),
                    Pressure.fromMillimetersOfMercury(79),
                    BloodPressureRecord.BodyPosition.BODY_POSITION_UNKNOWN).build());
            records.add(new RestingHeartRateRecord.Builder(meta, before, 57).build());
        } else {
            records.add(new StepsRecord.Builder(meta, now.minus(Duration.ofMinutes(30)), now.minus(Duration.ofMinutes(5)), steps).build());
        }
        getSystemService(HealthConnectManager.class).insertRecords(
                records,
                getMainExecutor(),
                new OutcomeReceiver<InsertRecordsResponse, HealthConnectException>() {
                    @Override
                    public void onResult(InsertRecordsResponse response) {
                        Log.i(TAG, "WROTE " + response.getRecords().size());
                        finish();
                    }

                    @Override
                    public void onError(HealthConnectException error) {
                        Log.e(TAG, "FAILED", error);
                        finish();
                    }
                });
    }
}
