import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]

class SessionEnvironment(unittest.TestCase):
    def launch(self, override):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);config=root/'config';config.mkdir()
            if override:(config/'session.env').write_text('export AQ_NO_ATOMIC=1\n')
            stub=root/'start';stub.write_text('#!/bin/sh\nprintf "%s\\n" "${AQ_NO_ATOMIC-unset}"\n');stub.chmod(0o755)
            wrapper=root/'wrapper';wrapper.write_text((ROOT/'bin/hyprland-g8d').read_text().replace('exec /usr/bin/start-hyprland','exec '+shlex.quote(str(stub))))
            env={**os.environ,'HOME':str(root),'G8D_CONFIG_DIR':str(config)};env.pop('AQ_NO_ATOMIC',None)
            return subprocess.check_output(['bash',str(wrapper)],env=env,text=True).strip()
    def test_per_machine_backend_override_reaches_compositor(self):self.assertEqual(self.launch(True),'1')
    def test_default_does_not_change_backend_for_other_users(self):self.assertEqual(self.launch(False),'unset')
