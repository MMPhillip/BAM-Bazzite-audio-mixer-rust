"""Pure state utilities for instantaneous UI with confirmed backend writes.

No audio I/O, subprocesses, GTK, or timers live here. The visible fader
never accepts an old status snapshot while a newer user write is unresolved.
A preview is a display-only association; it never claims audio was routed.
"""


class FaderConvergence:
    def __init__(self):
        self.desired = {}
        self.acknowledged = set()
        self.revisions = {}
        self.sequence = 0

    def edit(self, patch):
        self.sequence += 1
        for name, value in patch.items():
            self.desired[name] = value
            self.revisions[name] = self.sequence
            self.acknowledged.discard(name)

    def issue(self, patch):
        # Remember precisely which user edit produced this command. Values
        # alone cannot disambiguate 40 -> 20 -> 40 while 40 is in flight.
        return {name: self.revisions.get(name) for name in patch}

    def reply(self, patch, success, revisions=None):
        if revisions is None:
            revisions = self.issue(patch)
        if not success:
            # An explicit failure must not leave the control falsely settled.
            for name, value in patch.items():
                if (self.desired.get(name) == value and
                        self.revisions.get(name) == revisions.get(name)):
                    self.desired.pop(name, None)
                    self.acknowledged.discard(name)
            return
        for name, value in patch.items():
            if (self.desired.get(name) == value and
                    self.revisions.get(name) == revisions.get(name)):
                self.acknowledged.add(name)

    def reconcile(self, saved, in_flight=False, queued=False):
        # Some snapshots are issued BEFORE the final API acknowledgement.
        # Even after success, a 2-second poll may still show the old value.
        for name, value in list(self.desired.items()):
            if (not in_flight and not queued and name in self.acknowledged
                    and saved.get(name) == value):
                del self.desired[name]
                self.acknowledged.discard(name)
        return {**saved, **self.desired}


def project_associations(channels, moving):
    """Copy channel profiles and apply visual-only, pending user transfers."""
    projected = {key: {**profile, 'apps': list(profile.get('apps', []))}
                 for key, profile in channels.items()}
    for member, destination in moving.items():
        if destination not in projected:
            continue
        for channel in projected.values():
            channel['apps'] = [app for app in channel['apps'] if app != member]
        if member not in projected[destination]['apps']:
            projected[destination]['apps'].append(member)
    return projected
