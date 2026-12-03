# Sleep and display recovery

Manual sleep from the session menu and automatic sleep use `plugins/session_power.py`.
The selected power profile is saved before sleeping. The helper starts the locker
when needed, waits for valid monitor sizes, enables DPMS and waits five seconds
before requesting suspend. Unlocking during preparation cancels the request.
External sleep requests also checkpoint the profile through hypridle's
`before_sleep_cmd`. Resume restores the profile and checks actual Waybar layers.

The `fadeDpms` animation is disabled independently of other animations: a delayed
DPMS commit must not survive into an output hotplug or seat transition.

## Aquamarine atomic modeset crash workaround

Aquamarine 0.15.1 can crash in `CDRMAtomicRequest::restateConnectors` after resume
or a subsequent DPMS toggle. The saved crash should be examined before applying
this workaround. Related upstream report: https://github.com/hyprwm/aquamarine/issues/466.

The launcher reads an optional `~/.config/hyprland-g8d/session.env` before starting
Hyprland. On an affected machine this file can contain:

```sh
export AQ_NO_ATOMIC=1
```

This selects Aquamarine's legacy DRM implementation for this session only. It is
a workaround, not a repair of Aquamarine's framebuffer lifetime bug. Legacy DRM
may limit features such as VRR. It requires a new login to take effect; reloading
Hyprland's Lua configuration does not recreate its DRM backend. Verify both
screens and actual sleep/resume on the affected hardware. The source distribution
does not enable it for other users. To undo, remove this assignment and log in
again. The installer preserves this optional local file across updates.

Do not test suspend automatically during an update or restart an active compositor.
The existing applications must remain under the user's control.
