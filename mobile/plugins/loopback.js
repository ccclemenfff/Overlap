const fs = require('node:fs');
const path = require('node:path');
const { withAndroidManifest, withDangerousMod } = require('expo/config-plugins');

// The local Agent is reachable via adb reverse. Keep every non-loopback
// destination on the platform's encrypted transport policy in release builds.
module.exports = function loopback(config) {
  config = withAndroidManifest(config, mod => {
    mod.modResults.manifest.application[0].$['android:networkSecurityConfig'] = '@xml/agent_network_security';
    return mod;
  });
  return withDangerousMod(config, ['android', mod => {
    const dir = path.join(mod.modRequest.platformProjectRoot, 'app/src/main/res/xml');
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(path.join(dir, 'agent_network_security.xml'), [
      '<?xml version="1.0" encoding="utf-8"?>',
      '<network-security-config>',
      '  <domain-config cleartextTrafficPermitted="true">',
      '    <domain>127.0.0.1</domain>',
      '    <domain>localhost</domain>',
      '  </domain-config>',
      '</network-security-config>',
    ].join('\n'));
    return mod;
  }]);
};
