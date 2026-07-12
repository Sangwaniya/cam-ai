import time


class Tripwire:
    """
    Virtual tripwire geometry. Checks if an object's track path intersects a
    defined line segment. Instead of firing only once per track, each track
    re-arms after `cooldown` seconds so repeat crossings are still reported.
    """
    def __init__(self, p1, p2, cooldown=3.0):
        self.p1 = p1
        self.p2 = p2
        self.cooldown = cooldown
        self.last_fired = {}  # track_id -> ts of last crossing alert

    def ccw(self, A, B, C):
        """Helper to determine if points A,B,C are listed in counter-clockwise order."""
        return (C[1]-A[1]) * (B[0]-A[0]) > (B[1]-A[1]) * (C[0]-A[0])

    def intersect(self, A, B, C, D):
        """Return True if line segments AB and CD intersect."""
        return self.ccw(A, C, D) != self.ccw(B, C, D) and self.ccw(A, B, C) != self.ccw(A, B, D)

    def get_direction(self, A, B, C, D):
        """Returns a string indicating the direction of crossing across line CD."""
        cross_product = (B[0]-A[0])*(D[1]-C[1]) - (B[1]-A[1])*(D[0]-C[0])
        return "A_to_B" if cross_product > 0 else "B_to_A"

    def update(self, track_id: int, prev_point: tuple, curr_point: tuple, now=None):
        """
        Check if a track crossed the tripwire.
        Returns the crossing direction ("A_to_B" or "B_to_A") or None.
        Rate-limited per track by `cooldown` seconds.
        """
        now = time.time() if now is None else now
        if now - self.last_fired.get(track_id, float('-inf')) < self.cooldown:
            return None

        if self.intersect(prev_point, curr_point, self.p1, self.p2):
            self.last_fired[track_id] = now
            return self.get_direction(prev_point, curr_point, self.p1, self.p2)

        return None

    def cleanup(self, active_track_ids, now=None):
        """Drop cooldown state for tracks that no longer exist."""
        self.last_fired = {tid: t for tid, t in self.last_fired.items()
                           if tid in active_track_ids}
