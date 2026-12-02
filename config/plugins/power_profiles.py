"""Use the system Power Profiles API, including TuneD's compatible service."""

PROFILES = ('power-saver', 'balanced', 'performance')
SERVICES = (
    ('org.freedesktop.UPower.PowerProfiles', '/org/freedesktop/UPower/PowerProfiles'),
    ('net.hadess.PowerProfiles', '/net/hadess/PowerProfiles'),
)


def exchange(target=None, *, remember_choice=True):
    from gi.repository import Gio, GLib

    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
    for name, path in SERVICES:
        def call(method, args):
            return bus.call_sync(name, path, 'org.freedesktop.DBus.Properties',
                                 method, args, None, Gio.DBusCallFlags.NONE, 4000, None)

        try:
            data, = call('GetAll', GLib.Variant('(s)', (name,))).unpack()
        except GLib.Error as error:
            reason = Gio.DBusError.get_remote_error(error) or ''
            if reason.endswith(('.ServiceUnknown', '.NameHasNoOwner', '.UnknownInterface', '.UnknownObject')):
                continue
            raise
        if not data.get('Profiles'):
            continue
        active, available, warning = profile_state(data)
        if target is not None and target != active:
            if target not in available:
                raise RuntimeError('Этот профиль сейчас недоступен.')
            call('Set', GLib.Variant('(ssv)', (name, 'ActiveProfile', GLib.Variant('s', target))))
            data, = call('GetAll', GLib.Variant('(s)', (name,))).unpack()
            if data.get('ActiveProfile') != target:
                raise RuntimeError('Система не подтвердила смену профиля.')
            if remember_choice:remember(target)
            return profile_state(data)
        if target is not None and remember_choice:remember(target)
        return active, available, warning
    return None, (), ''


def profile_state(data):
    reported = {item.get('Profile') for item in data['Profiles']}
    if data.get('PerformanceInhibited'):
        reported.discard('performance')
    return (data.get('ActiveProfile'), tuple(profile for profile in PROFILES if profile in reported),
            data.get('PerformanceDegraded') or '')


def preference_path():
    from pathlib import Path
    return Path(__file__).resolve().parent.parent / 'power-profile.json'


def remember(profile):
    import json
    import os
    import tempfile
    if profile not in PROFILES:raise ValueError('Unknown power profile')
    path=preference_path()
    fd,name=tempfile.mkstemp(prefix='.power-profile-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as stream:json.dump({'profile':profile},stream)
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)


def restore():
    import json
    try:profile=json.loads(preference_path().read_text()).get('profile')
    except (OSError,ValueError,TypeError,AttributeError):return
    if profile in PROFILES:return exchange(profile,remember_choice=False)
