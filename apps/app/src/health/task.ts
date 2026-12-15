import { defineBackgroundSync } from './background';
import { syncHealthConnect } from './service';

// Imported once, at the top of src/app/_layout.tsx, so the task exists whenever Android starts the
// app to run it. A skipped run (not connected, signed out, no background permission) counts as
// done; only a failed sync reports failure.
defineBackgroundSync(async () => {
  const { report } = await syncHealthConnect('background');
  return report ? report.ok : true;
});
