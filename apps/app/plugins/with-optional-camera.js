// Config plugin: say that the camera is optional. The CAMERA permission alone makes Google Play hide
// the app from devices without a camera, and every part of healthsync works without one.
const { withAndroidManifest } = require('expo/config-plugins');

const CAMERA = 'android.hardware.camera';

function addOptionalCamera(manifest) {
  const features = (manifest['uses-feature'] ??= []);
  if (!features.some((f) => f.$['android:name'] === CAMERA)) {
    features.push({ $: { 'android:name': CAMERA, 'android:required': 'false' } });
  }
  return manifest;
}

module.exports = function withOptionalCamera(config) {
  return withAndroidManifest(config, (mod) => {
    addOptionalCamera(mod.modResults.manifest);
    return mod;
  });
};

module.exports.addOptionalCamera = addOptionalCamera;
