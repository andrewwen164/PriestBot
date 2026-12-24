"""Opt-in, position-verified patrol over a manually walked route.

Routes are kept in config.json; no inferred obstacle paths. Position and facing
must come from fresh, validated PriestBridge optical telemetry. The recorder
learns the coordinate/facing relationship from the user's walked segments,
not an assumed WoW axis convention. This is NOT obstacle avoidance.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import atan2, cos, hypot, pi, sin, isfinite

TAU = 2 * pi
TRAIL_SAMPLE_YARDS = 1.3
TRAIL_MAX_LEG_YARDS = 5.0
TRAIL_MAX_POINTS = 30000  # memory/JSON safety cap, not a distance-radius limit
# If a fight begins before the very first readable patrol pose, the character
# may already have walked away from Point B. Allow a bounded initial rejoin
# instead of requiring it to be within 3.5 yards of a breadcrumb. Once the
# route is anchored, ordinary combat recovery retains the existing continuous
# pose/movement/obstacle safety gates without this initial-bootstrap limit.
INITIAL_REJOIN_MAX_YARDS = 40.0
PATROL_LOOKAHEAD_YARDS = 8.5
PATROL_STRAIGHT_CORRIDOR_YARDS = 1.2
# The visual steering target is independent of the closely sampled trail nodes.
# Stay closer to the route at bends, but avoid repeatedly stopping at nodes.
PATROL_TURN_LOOKAHEAD_YARDS = 2.7
PATROL_TURN_ANGLE_RAD = .52


def wrap(angle: float) -> float:
    return (angle + pi) % TAU - pi


@dataclass(frozen=True)
class Pose:
    x: float
    y: float
    map_id: int
    facing: float
    tick: int

    def valid(self) -> bool:
        return (all(isfinite(v) for v in (self.x, self.y, self.facing))
                and abs(self.x) < 838860 and abs(self.y) < 838860
                and 0 <= self.map_id < 65536 and 0 <= self.facing < TAU
                and 0 <= self.tick < 256)


def from_observation(obs) -> Pose | None:
    fields = (obs.player_world_x, obs.player_world_y,
              obs.player_world_map, obs.player_world_facing, obs.position_tick)
    if any(v is None for v in fields):
        return None
    try:
        pose = Pose(float(fields[0]), float(fields[1]), int(fields[2]),
                    float(fields[3]), int(fields[4]))
        return pose if pose.valid() else None
    except (TypeError, ValueError, OverflowError):
        return None


def distance(a, b) -> float:
    return hypot(a['x'] - b['x'], a['y'] - b['y'])


def _point(p: Pose) -> dict:
    return dict(x=round(p.x, 2), y=round(p.y, 2),
                map_id=p.map_id, facing=round(p.facing, 5))


def append_trail_sample(points: list[dict], pose: Pose) -> list[dict]:
    """Accumulate a walked A-to-B breadcrumb trail without user waypoint clicks.

    Called by the read-only background recorder. A discontinuous reading is
    rejected rather than connecting distant points across unknown terrain.
    """
    if not pose.valid():
        raise ValueError('Outdoor position/facing unreadable during trail recording')
    p = _point(pose)
    if not points:
        return [p]
    if p['map_id'] != points[0]['map_id']:
        raise ValueError('Map changed during trail recording; start and end must share a map')
    step = distance(points[-1], p)
    if step > TRAIL_MAX_LEG_YARDS:
        raise ValueError('Position jumped over 5 yards between samples; route not safe to replay')
    if step < TRAIL_SAMPLE_YARDS:
        return points
    if len(points) >= TRAIL_MAX_POINTS:
        raise ValueError('Too many recorded samples; split this exceptionally long route')
    points.append(p)
    return points


def finish_two_point_route(points: list[dict], end_pose: Pose) -> dict:
    """Finish the trail using the actual End marker and calibrate walked turns.

    The user selects only Start/End; intermediate samples are recorded silently.
    Avoid guessing a heading sign from a perfectly straight walk: there must
    be enough variation in walked bearings to distinguish both possibilities.
    """
    if not end_pose.valid() or not points:
        raise ValueError('Start and End must have readable world positions')
    end = _point(end_pose)
    if end['map_id'] != points[0]['map_id']:
        raise ValueError('Start and End must be on the same map')
    tail = distance(points[-1], end)
    if tail > TRAIL_MAX_LEG_YARDS:
        raise ValueError('End was too far from the latest recorded trail sample')
    trail = [*points] if tail < .5 else [*points, end]
    if len(trail) < 3 or distance(trail[0], trail[-1]) < 4.0:
        raise ValueError('Walk at least 4 yards from Start to End to record a route')
    pairs = []
    for a, b in zip(trail, trail[1:]):
        if distance(a, b) >= 1.0:
            pairs.append((atan2(b['y']-a['y'], b['x']-a['x']), b['facing']))
    if len(pairs) < 2:
        raise ValueError('Not enough position samples for heading calibration')
    fits = []
    for sign in (-1, 1):
        diffs = [wrap(bearing-sign*face) for bearing, face in pairs]
        offset = atan2(sum(sin(d) for d in diffs), sum(cos(d) for d in diffs))
        errors = [abs(wrap(d-offset)) for d in diffs]
        fits.append((max(errors), sign, offset))
    fits.sort()
    best, other = fits
    if best[0] > .42 or other[0]-best[0] < .20:
        raise ValueError('Heading calibration ambiguous: walk a gentle bend between Start and End, facing forward')
    _, sign, offset = best
    return {'mode':'ping_pong', 'points':trail, 'map_id':trail[0]['map_id'],
            'heading_sign':sign, 'heading_offset':round(offset,6), 'verified_walk':True}


def add_waypoint(points: list[dict], pose: Pose, *, radius: float = 25.,
                 max_waypoints: int = 12) -> list[dict]:
    """Record while manually walking the safe loop. Does not press a key."""
    if not pose.valid():
        raise ValueError('Outdoor position/facing unreadable; cannot record waypoint')
    if len(points) >= max_waypoints:
        raise ValueError('Maximum waypoint count reached')
    new = _point(pose)
    if points:
        if pose.map_id != points[0]['map_id']:
            raise ValueError('All waypoints must be on the same map')
        if distance(points[0], new) > radius - .5:
            raise ValueError(f'Waypoint exceeds the {radius:.0f}-yard anchor boundary')
        leg = distance(points[-1], new)
        if leg < 2.0:
            raise ValueError('Move at least 2 yards before recording another waypoint')
        if leg > 14.0:
            raise ValueError('Waypoints must be at most 14 yards apart; walk the intervening path')
    return [*points, new]


def close_route(points: list[dict], pose: Pose, *, radius: float = 25.) -> dict:
    """Require a real return to the start; derive facing calibration from walk."""
    if len(points) < 3:
        raise ValueError('Record at least three distinct waypoints')
    if not pose.valid() or pose.map_id != points[0]['map_id']:
        raise ValueError('Map changed or position unavailable')
    end = _point(pose)
    if distance(points[0], end) > 2.0:
        raise ValueError('Walk back within 2 yards of the start to close the loop')
    if distance(points[-1], points[0]) > 14.0:
        raise ValueError('Closing leg is too long; record an intermediate waypoint')
    pairs = []
    for a, b in zip(points, [*points[1:], end]):
        length = distance(a, b)
        if length >= 2.0:
            pairs.append((atan2(b['y'] - a['y'], b['x'] - a['x']), b['facing']))
    if len(pairs) < 3:
        raise ValueError('Need at least three walk segments for heading calibration')
    fits = []
    for sign in (-1, 1):
        diffs = [wrap(bearing - sign * face) for bearing, face in pairs]
        offset = atan2(sum(sin(d) for d in diffs), sum(cos(d) for d in diffs))
        errors = [abs(wrap(d - offset)) for d in diffs]
        fits.append((max(errors), sign, offset))
    fits.sort()
    best, other = fits
    # Requires turns with distinct bearings; never guess axis direction from
    # a nearly straight route or from sideways/strafing demonstrations.
    if best[0] > .42 or other[0] - best[0] < .20:
        raise ValueError('Heading calibration ambiguous. Walk the loop forward with visible turns; avoid strafing')
    _, sign, offset = best
    return {'points': points, 'radius': radius, 'map_id': points[0]['map_id'],
            'heading_sign': sign, 'heading_offset': round(offset, 6), 'verified_walk': True}


def validate_route(route: dict, radius: float = 25.) -> bool:
    try:
        points = route['points']
        if route.get('mode') == 'ping_pong':
            if (route.get('verified_walk') is not True
                    or not 3 <= len(points) <= TRAIL_MAX_POINTS
                    or route['heading_sign'] not in (-1, 1)
                    or not isfinite(float(route['heading_offset']))):
                return False
            anchor = points[0]
            return (all(p['map_id'] == anchor['map_id'] == route['map_id']
                        and all(isfinite(p[k]) for k in ('x','y','facing'))
                        for p in points)
                    and distance(anchor, points[-1]) >= 4.0
                    and all(0 < distance(a,b) <= TRAIL_MAX_LEG_YARDS
                            for a,b in zip(points,points[1:])))
        if (route.get('verified_walk') is not True or not 3 <= len(points) <= 12
                or abs(float(route['radius']) - radius) > 1e-6
                or route['heading_sign'] not in (-1, 1)
                or not isfinite(float(route['heading_offset']))):
            return False
        anchor = points[0]
        if not all(p['map_id'] == anchor['map_id'] == route['map_id']
                   and all(isfinite(p[k]) for k in ('x','y','facing'))
                   and distance(anchor, p) <= radius - .5 for p in points):
            return False
        return all(distance(a, b) <= 14.0 for a, b in
                   zip(points, [*points[1:], points[0]]))
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


@dataclass(frozen=True)
class PatrolStep:
    action: str | None
    reason: str
    duration_s: float | None = None
    heading_error_rad: float = 0.0


class PatrolNavigator:
    """Observed breadcrumb travel with nearest recorded-route rejoining."""
    def __init__(self, route: dict, *, radius: float = 25.):
        if not validate_route(route, radius):
            raise ValueError('Invalid or uncalibrated walked patrol loop')
        self.route = route
        self.radius = radius
        self.index: int | None = None
        self.direction = 1
        self.last_tick: int | None = None
        self.last_tick_at: float | None = None
        self.pose_wait_since: float | None = None
        self.paused_reason: str | None = None
        self.pending_move: tuple[float, float, float] | None = None
        self.no_progress_count = 0
        self.last_turn_facing: float | None = None
        self.turn_failed = 0
        self.recovery_index: int | None = None  # nearest rejoin waypoint, then resume saved direction
        self.jump_attempts = 0
        self.jump_burst_remaining = 0
        self.stride_yards = 0.0
        self.last_stride_pose: Pose | None = None

    def reset_stride(self) -> None:
        """A completed 360 scan or a new pull begins a fresh travel stride."""
        self.stride_yards = 0.0
        self.last_stride_pose = None

    def record_patrol_progress(self, pose: Pose | None) -> None:
        """Count only observed outdoor travel, not W keypress duration."""
        if (pose is None or not pose.valid() or
                pose.map_id != self.route['map_id'] or
                self.index is None or self.recovery_index is not None):
            self.last_stride_pose = None
            return
        _, gap = self._nearest_waypoint(pose)
        if gap > 3.5:
            self.last_stride_pose = None
            return
        if self.last_stride_pose is not None:
            moved = hypot(pose.x - self.last_stride_pose.x,
                          pose.y - self.last_stride_pose.y)
            if .10 <= moved <= 8.0:
                self.stride_yards += moved
        self.last_stride_pose = pose

    def _advance_past_waypoints(self, pose: Pose) -> None:
        """Do not turn back to breadcrumbs already crossed in a long stride."""
        if self.route.get('mode') != 'ping_pong' or self.recovery_index is not None:
            return
        points = self.route['points']
        previous = self.index - self.direction
        candidates = [previous]
        walked = 0.0
        while len(candidates) < 14:
            next_index = candidates[-1] + self.direction
            if not 0 <= next_index < len(points):
                break
            walked += distance(points[candidates[-1]], points[next_index])
            if walked > PATROL_LOOKAHEAD_YARDS + 5:
                break
            candidates.append(next_index)
        nearest = min(candidates, key=lambda i: distance(points[i], vars(pose)))
        if (nearest != previous and
                distance(points[nearest], vars(pose)) <= 2.0):
            self._resume_after(nearest, keep_direction=True)

    def _lookahead(self, pose: Pose) -> int:
        """Look farther down near-straight recorded trail, never cut a bend."""
        if self.recovery_index is not None or self.route.get('mode') != 'ping_pong':
            return self.index
        points = self.route['points']
        previous = self.index - self.direction
        target = self.index
        walked = 0.0
        candidate = previous
        while True:
            following = candidate + self.direction
            if not 0 <= following < len(points):
                break
            walked += distance(points[candidate], points[following])
            if walked > PATROL_LOOKAHEAD_YARDS:
                break
            endpoint = points[following]
            vx, vy = endpoint['x'] - pose.x, endpoint['y'] - pose.y
            norm = hypot(vx, vy)
            if norm < .1:
                target = following
                candidate = following
                continue
            # Every intermediate breadcrumb must remain near the straight
            # direction of travel. Sharp turns force a shorter movement.
            if any(abs((p['x'] - pose.x) * vy - (p['y'] - pose.y) * vx) / norm
                   > PATROL_STRAIGHT_CORRIDOR_YARDS
                   for p in (points[k] for k in range(
                       min(previous, following), max(previous, following) + 1))):
                break
            target = following
            candidate = following
        return target

    def _steering_goal(self, pose: Pose) -> tuple[dict, int]:
        """A point *along the recorded polyline*, never a node-by-node stop.

        Compute an arc-length lookahead from the projection onto the active
        leg. Smooth shallow bends and shorten the lookahead at sharp corners
        to avoid walking through terrain on the inside of the corner.
        """
        if self.route.get('mode') != 'ping_pong' or self.recovery_index is not None:
            target = self.recovery_index if self.recovery_index is not None else self.index
            return self.route['points'][target], target
        points = self.route['points']
        prev = self.index - self.direction
        a, b = points[prev], points[self.index]
        dx, dy = b['x'] - a['x'], b['y'] - a['y']
        t = max(0., min(1., ((pose.x-a['x'])*dx+(pose.y-a['y'])*dy) /
                              max(1.e-8, dx*dx+dy*dy)))
        x, y = a['x']+t*dx, a['y']+t*dy
        remaining = PATROL_LOOKAHEAD_YARDS
        cursor = prev
        start_x, start_y = x, y
        last_dx, last_dy = dx, dy
        while True:
            following = cursor + self.direction
            if not 0 <= following < len(points):
                return {'x': start_x, 'y': start_y}, cursor
            endpoint = points[following]
            sx, sy = endpoint['x']-start_x, endpoint['y']-start_y
            leg = hypot(sx, sy)
            if leg < 1.e-5:
                # Pose is already at this breadcrumb; continue ahead along
                # the polyline rather than targeting the same point again.
                start_x, start_y = endpoint['x'], endpoint['y']
                cursor = following
                continue
            if cursor != prev:
                cross = abs(atan2(last_dx*sy - last_dy*sx,
                                  last_dx*sx + last_dy*sy))
                if cross > PATROL_TURN_ANGLE_RAD:
                    # Approach a significant bend on its original tangent,
                    # then blend around it once within ~2.5 yards. Otherwise
                    # an 8-yard pursuit target cuts through unrecorded ground.
                    if hypot(start_x-pose.x, start_y-pose.y) > 2.5:
                        return {'x': start_x, 'y': start_y}, cursor
                    remaining = min(remaining, PATROL_TURN_LOOKAHEAD_YARDS)
            if leg >= remaining:
                fraction = remaining/leg
                return {'x': start_x+sx*fraction, 'y': start_y+sy*fraction}, following
            remaining -= leg
            last_dx, last_dy = sx, sy
            start_x, start_y = endpoint['x'], endpoint['y']
            cursor = following

    def interrupt_for_combat(self) -> None:
        """Preserve the route leg, but abandon pre-combat motor/tick evidence."""
        self.pending_move = None
        self.no_progress_count = 0
        self.last_turn_facing = None
        self.turn_failed = 0
        self.jump_burst_remaining = 0
        self.last_tick = None
        self.last_tick_at = None
        self.pose_wait_since = None
        self.reset_stride()

    def pause(self, reason: str) -> PatrolStep:
        self.paused_reason = reason
        return PatrolStep(None, 'PATROL PAUSED: ' + reason)

    def wait_for_pose(self, reason: str, now: float) -> PatrolStep:
        """Wait briefly for restricted/stale pose data without walking blind."""
        if self.pose_wait_since is None:
            self.pose_wait_since = now
        if now - self.pose_wait_since >= 8.0:
            return self.pause(f'{reason} for 8 seconds')
        return PatrolStep(None, 'PATROL WAIT: ' + reason)

    def _nearest_waypoint(self, pose: Pose) -> tuple[int, float]:
        points = self.route['points']
        nearest = min(range(len(points)), key=lambda i: distance(points[i], vars(pose)))
        return nearest, distance(points[nearest], vars(pose))

    def _resume_after(self, waypoint_index: int, *, keep_direction: bool) -> None:
        """Choose the next waypoint without stepping beyond either endpoint."""
        last = len(self.route['points']) - 1
        if waypoint_index == 0:
            self.direction = 1
        elif waypoint_index == last:
            self.direction = -1
        elif not keep_direction:
            # First anchor defaults to returning toward A from the B half of
            # the trail. A first-frame anchor at B is therefore B -> A.
            self.direction = -1 if waypoint_index >= last / 2 else 1
        self.index = waypoint_index + self.direction

    def anchor_from_pose(self, pose: Pose | None) -> bool:
        """Remember the recorded leg before a pull moves us off the trail.

        This is bookkeeping only: it sends no inputs and cannot authorize
        movement without the fresh-pose checks in ``decide``. In particular,
        starting at the recorded End selects the reverse leg toward Start.
        """
        if self.index is not None:
            return True
        if pose is None or not pose.valid() or pose.map_id != self.route['map_id']:
            return False
        points = self.route['points']
        nearest, gap = self._nearest_waypoint(pose)
        if gap > (INITIAL_REJOIN_MAX_YARDS if self.route.get('mode') == 'ping_pong'
                  else 3.5):
            return False
        if self.route.get('mode') == 'ping_pong':
            self._resume_after(nearest, keep_direction=False)
            if gap > 3.5:
                # Position was first readable after the initial pull. Safely
                # return to the nearest recorded breadcrumb, then continue.
                self.recovery_index = nearest
        else:
            self.index = (nearest + 1) % len(points)
        return True

    def decide(self, pose: Pose | None, now: float, *, continuous: bool = False) -> PatrolStep:
        if self.paused_reason:
            return PatrolStep(None, 'PATROL PAUSED: ' + self.paused_reason)
        if pose is None or not pose.valid():
            return self.wait_for_pose('outdoor position/facing unreadable; no blind movement', now)
        if pose.map_id != self.route['map_id']:
            return self.pause('zone/map changed')
        if pose.tick != self.last_tick:
            self.last_tick, self.last_tick_at = pose.tick, now
            self.pose_wait_since = None
        elif self.last_tick_at is not None and now - self.last_tick_at > 1.6:
            return self.wait_for_pose('position telemetry stopped updating', now)
        else:
            self.pose_wait_since = None
        anchor = self.route['points'][0]
        ping_pong = self.route.get('mode') == 'ping_pong'
        if not ping_pong and distance(anchor, vars(pose)) >= self.radius - .5:
            return self.pause('25-yard starting-position boundary reached')
        points = self.route['points']
        if self.index is None:
            if not self.anchor_from_pose(pose):
                limit = (INITIAL_REJOIN_MAX_YARDS if ping_pong else 3.5)
                return self.pause(
                    f'no initial anchor within {limit:g} yards of '
                    'recorded trail; manually return to the route')
        if ping_pong:
            # Endpoint reversals must interrupt a continuous W hold; the
            # nearest-waypoint skip below can otherwise reverse direction
            # without first stopping forward motion.
            if (self.recovery_index is None and self.index in (0, len(points)-1)
                    and distance(points[self.index], vars(pose)) <= 1.3):
                self.direction *= -1
                self.index += self.direction
                self.pending_move = None
                self.no_progress_count = 0
                self.jump_attempts = 0
                self.jump_burst_remaining = 0
                endpoint = 'B' if self.direction == -1 else 'A'
                toward = 'A' if self.direction == -1 else 'B'
                return PatrolStep(None,
                    f'PATROL: reached {endpoint}; reversing toward {toward} before walking')
            # The next and previous breadcrumbs define the active corridor.
            # When combat pulls the character off that segment, rejoin the
            # closest recorded waypoint, then continue in the original travel
            # direction. Exact retracing of every previous breadcrumb is not
            # required, but every motor command still checks fresh telemetry.
            prev = self.index - self.direction
            if self.recovery_index is None:
                self._advance_past_waypoints(pose)
                prev = self.index - self.direction
                a, b = points[prev], points[self.index]
                dx,dy=b['x']-a['x'],b['y']-a['y']
                fraction=max(0.,min(1.,((pose.x-a['x'])*dx+(pose.y-a['y'])*dy)/(dx*dx+dy*dy)))
                off=hypot(pose.x-(a['x']+fraction*dx),pose.y-(a['y']+fraction*dy))
                if off > 3.5:
                    self.recovery_index, _ = self._nearest_waypoint(pose)
                    self._resume_after(self.recovery_index, keep_direction=True)
                    self.pending_move = None
                    self.no_progress_count = 0
                    self.jump_burst_remaining = 0
                    self.jump_attempts = 0
                    self.last_turn_facing = None
                    self.turn_failed = 0
        waypoint_index = (self.recovery_index if self.recovery_index is not None
                          else self._lookahead(pose))
        waypoint = points[waypoint_index]
        dist = distance(waypoint, vars(pose))
        if self.recovery_index is not None and dist <= 1.3:
            # The next decision follows the original A/B direction from the
            # successfully reached rejoin point.
            self.recovery_index = None
            self.pending_move = None
            self.no_progress_count = 0
            self.jump_attempts = 0
            self.jump_burst_remaining = 0
            self.last_turn_facing = None
            return PatrolStep(None, f'PATROL RECOVERED: rejoined recorded route; '
                                    f'resuming toward {self.index + 1}/{len(points)}')
        if (self.recovery_index is None and
                distance(points[self.index], vars(pose)) <= 1.3):
            reached_endpoint = ping_pong and self.index in (0, len(points)-1)
            if ping_pong:
                if reached_endpoint:
                    self.direction *= -1
                self.index += self.direction
            else:
                self.index = (self.index + 1) % len(points)
            self.no_progress_count = 0
            self.pending_move = None
            self.jump_attempts = 0
            self.jump_burst_remaining = 0
            if not continuous or reached_endpoint:
                if reached_endpoint:
                    endpoint = 'B' if self.direction == -1 else 'A'
                    toward = 'A' if self.direction == -1 else 'B'
                    return PatrolStep(None,
                        f'PATROL: reached {endpoint}; reversing toward {toward} before walking')
                return PatrolStep(None,
                    f'PATROL: reached waypoint; next {self.index + 1}/{len(points)}')
            # Continuous W stays down as it passes ordinary breadcrumbs.
            # Endpoint reversals still stop so turning around is deliberate.
        # For ping-pong trails, a planned move is NOT proof W was held.
        # The live motor owns confirmed forward-progress monitoring, starting
        # only after the actual keyDown succeeds. The old 360ms check fired
        # while a motor was still starting and falsely declared obstacles.
        if not ping_pong and self.pending_move is not None:
            px, py, sent_at = self.pending_move
            if now - sent_at > .36:
                moved = hypot(pose.x - px, pose.y - py)
                if moved < .23:
                    self.no_progress_count += 1
                else:
                    self.no_progress_count = 0
                self.pending_move = None
            if self.no_progress_count >= 3:
                if ping_pong and self.jump_attempts < 6:
                    self.jump_attempts += 1
                    self.no_progress_count = 0
                    self.jump_burst_remaining = min(2, 6 - self.jump_attempts)
                    # A jump is a single keypress; recheck coordinates before
                    # every further move or jump. Never jump indefinitely.
                    return PatrolStep('patrol_jump',
                        f'PATROL: blocked, trying jump {self.jump_attempts}/6')
                return self.pause('no movement progress after six jump attempts; possible obstacle')
        if not ping_pong and self.jump_burst_remaining > 0:
            self.jump_burst_remaining -= 1
            self.jump_attempts += 1
            return PatrolStep('patrol_jump',
                              f'PATROL: obstacle jump {self.jump_attempts}/6')
        waypoint, waypoint_index = self._steering_goal(pose)
        dist = distance(waypoint, vars(pose))
        bearing = atan2(waypoint['y'] - pose.y, waypoint['x'] - pose.x)
        facing_target = (bearing - self.route['heading_offset']) / self.route['heading_sign']
        err = wrap(facing_target - pose.facing)
        if abs(err) > .17:
            if self.last_turn_facing is not None:
                if abs(wrap(pose.facing - self.last_turn_facing)) < .025:
                    self.turn_failed += 1
                else:
                    self.turn_failed = 0
                if self.turn_failed >= 4:
                    return self.pause('turn control did not change facing')
            self.last_turn_facing = pose.facing
            action = 'turn_left' if err > 0 else 'turn_right'
            seconds = max(.05, min(.18, abs(err) / 3.2))
            prefix = 'PATROL RECOVERY' if self.recovery_index is not None else 'PATROL'
            return PatrolStep(action, f'{prefix}: smooth steering toward route {waypoint_index + 1}/{len(points)}', seconds, abs(err))
        self.last_turn_facing = None
        self.turn_failed = 0
        # Longer straight-path holds, with a fresh position check after each.
        # During recovery/legacy patrol, retain the old conservative pulses.
        long_stride = ping_pong and self.recovery_index is None
        length = (min(5.8, max(.35, dist - .8)) if long_stride
                  else min(2.2, dist * .55))
        projected = {'x':pose.x + length * cos(bearing), 'y':pose.y + length * sin(bearing)}
        if not ping_pong and distance(anchor, projected) >= self.radius - .3:
            return self.pause('next step could cross patrol boundary')
        seconds = max(.05, min(.83 if long_stride else .33, length / 7.0))
        if not ping_pong and self.pending_move is None:
            self.pending_move = (pose.x, pose.y, now)
        prefix = 'PATROL RECOVERY' if self.recovery_index is not None else 'PATROL'
        return PatrolStep('move_forward', f'{prefix}: walking toward waypoint {waypoint_index + 1}/{len(points)}', seconds)


class PatrolForwardProgressWatchdog:
    """Evidence of an actual continuous W hold; no imaginary obstacle jumps.

    Arming occurs only AFTER the foreground keyboard driver successfully
    sends keyDown(W). While steering around corners, lack of forward travel
    is normal: only a straight, heading-aligned hold counts toward a stall.
    Fresh pose ticks and measurable XY distance are both required. This
    cannot distinguish a solid collision from a wrong movement binding, so
    the resulting diagnostic must never claim an obstacle is confirmed.
    """

    def __init__(self, *, min_straight_s: float = 3.0,
                 progress_yards: float = .5, min_fresh_samples: int = 5):
        self.min_straight_s = min_straight_s
        self.progress_yards = progress_yards
        self.min_fresh_samples = min_fresh_samples
        self.armed = False
        self.origin: Pose | None = None
        self.straight_since: float | None = None
        self.last_tick: int | None = None
        self.fresh_samples = 0

    def arm_after_keydown(self, pose: Pose | None, now: float) -> None:
        if pose is None or not pose.valid():
            raise ValueError('Cannot monitor patrol W without a readable start pose')
        self.armed = True
        self.origin = pose
        self.straight_since = None
        self.last_tick = pose.tick
        self.fresh_samples = 0

    def observe(self, pose: Pose | None, now: float, steering: str) -> str | None:
        if not self.armed:
            return None
        if pose is None or not pose.valid() or pose.map_id != self.origin.map_id:
            return 'patrol pose unavailable during confirmed W hold'
        if steering != 'forward':
            # Steering or turning in place cannot be diagnosed as a blocked W.
            self.origin = pose
            self.straight_since = None
            self.last_tick = pose.tick
            self.fresh_samples = 0
            return None
        if self.straight_since is None:
            self.straight_since = now
            self.origin = pose
            self.last_tick = pose.tick
            self.fresh_samples = 0
            return None
        if pose.tick == self.last_tick:
            return None
        self.last_tick = pose.tick
        self.fresh_samples += 1
        travelled = hypot(pose.x - self.origin.x, pose.y - self.origin.y)
        if travelled >= self.progress_yards:
            self.origin = pose
            self.straight_since = now
            self.fresh_samples = 0
            return None
        if (now - self.straight_since >= self.min_straight_s and
                self.fresh_samples >= self.min_fresh_samples):
            return (f'continuous W produced only {travelled:.2f}yd in '
                    f'{now-self.straight_since:.1f}s with '
                    f'{self.fresh_samples} fresh positions; check movement '
                    'binding, motor dispatch, immobilization, and telemetry '
                    '(obstacle not confirmed)')
        return None


class MovingPatrolScanner:
    """Rate-limit *new target acquisition* during a confirmed safe W hold.

    The caller first obtains a fresh native addon observation and checks
    ``live_patrol_steering``. This planner only requests Tab when the addon
    explicitly reports NO selected target. It cannot press Tab, change
    steering, or declare a hit; the foreground motor owns those operations.
    State survives across consecutive 10-second motor safety holds.
    """

    def __init__(self):
        self.last_scan_at: float | None = None
        self.scan_attempts = 0

    def due(self, observation, now: float, config) -> bool:
        if not (config.patrol_moving_scan_enabled and
                config.enable_patrol and config.enable_movement and
                config.telemetry_source == 'addon' and
                config.input_mode == 'foreground'):
            return False
        if not (observation.target_exists is False and
                observation.player_in_combat is False and
                observation.mobs_attacking in (0, None) and
                observation.player_dead is not True and
                observation.casting is not True and
                observation.hp > config.heal_below and
                observation.mana >= config.drink_below):
            return False
        if self.last_scan_at is None:
            # Do not immediately Tab on patrol entry or after an unrelated
            # action. Let the first travel window establish live telemetry.
            self.last_scan_at = now
            return False
        if now - self.last_scan_at < config.patrol_moving_scan_interval_s:
            return False
        return True

    def note_sent(self, when: float) -> None:
        """Advance the cooldown only after input was actually dispatched."""
        self.last_scan_at = when
        self.scan_attempts += 1


def live_patrol_steering(navigator: PatrolNavigator, observation, config, now: float) -> tuple[str, str]:
    """Live motor probe. Stop W *before* the main engine processes any threat.

    No UI, Win32 or game IO here: all behavior is unit-testable. This path
    intentionally has stricter stale-pose limits than the idle patrol WAIT,
    because a stuck telemetry frame must not leave a character walking.
    """
    if observation.player_dead is True:
        return 'stop', 'confirmed player death'
    if (observation.player_in_combat is not False or
            observation.mobs_attacking not in (0, None) or
            observation.target_exists is True or
            (observation.target_exists is None and observation.target_hp > 0)):
        # Includes a selected corpse: hand control to the main engine's
        # existing loot/target lifecycle instead of Tab-cycling away.
        return 'stop', 'target or combat detected'
    if observation.hp <= config.heal_below or observation.mana < config.drink_below:
        return 'stop', 'health/mana requires attention'
    pose = from_observation(observation)
    if pose is None or pose.map_id != navigator.route['map_id']:
        return 'stop', 'patrol pose unavailable or map changed'
    if (pose.tick == navigator.last_tick and navigator.last_tick_at is not None
            and now - navigator.last_tick_at >= .65):
        return 'stop', 'patrol pose stale; releasing W'
    navigator.record_patrol_progress(pose)
    if navigator.stride_yards >= config.patrol_stride_yards:
        return 'stop', f'{navigator.stride_yards:.1f} yards reached; scan due'
    step = navigator.decide(pose, now, continuous=True)
    if step.action == 'move_forward':
        return 'forward', ''
    if step.action in ('turn_left', 'turn_right'):
        if step.heading_error_rad > .70:
            return 'stop', 'sharp corner; align before walking'
        return step.action, ''
    return 'stop', step.reason


def safe_kite_strafe(navigator: PatrolNavigator | None, pose: Pose | None,
                     *, step_yards: float = 1.1) -> str | None:
    """Only choose a lateral retreat if the predicted endpoint lies on the recorded path.

    No terrain / enemy location inference. Reject unknown pose, off-route motion,
    endpoint turnarounds, oblique turns, and any unrecorded sidestep. Calling
    code must also require real multi-aggro and no active spell cast.
    """
    if (navigator is None or pose is None or not pose.valid() or
            navigator.index is None or navigator.recovery_index is not None or
            navigator.route.get('mode') != 'ping_pong' or
            navigator.route.get('map_id') != pose.map_id or
            navigator.paused_reason):
        return None
    points = navigator.route['points']
    behind = navigator.index - navigator.direction
    retreat = behind - navigator.direction
    if not 0 <= retreat < len(points):
        return None
    goal = points[retreat]
    vx, vy = goal['x'] - pose.x, goal['y'] - pose.y
    goal_dist = hypot(vx, vy)
    if goal_dist < step_yards * 1.4:
        return None
    # Patrol calibration maps WoW-facing radians into world-map direction.
    world_face = (navigator.route['heading_sign'] * pose.facing +
                  navigator.route['heading_offset'])
    sign = navigator.route['heading_sign']
    candidates = (("strafe_left", world_face + sign * pi / 2),
                  ("strafe_right", world_face - sign * pi / 2))
    # Restrict corridor comparisons to local trail segments, not a distant
    # crossing of the A-B path that happens to occupy the same coordinates.
    start = max(0, min(behind, retreat) - 4)
    end = min(len(points) - 1, max(behind, retreat) + 4)
    segments = list(zip(points[start:end], points[start + 1:end + 1]))
    def corridor_distance(x, y):
        best = float('inf')
        for a, b in segments:
            dx, dy = b['x']-a['x'], b['y']-a['y']
            t = max(0., min(1., ((x-a['x'])*dx + (y-a['y'])*dy) /
                                   max(1.e-6, dx*dx + dy*dy)))
            best = min(best, hypot(x-(a['x']+t*dx), y-(a['y']+t*dy)))
        return best
    if corridor_distance(pose.x, pose.y) > .7:
        return None
    for action, direction in candidates:
        dx, dy = cos(direction), sin(direction)
        # A strafe must lead chiefly *back along the previously walked path*.
        if (dx * vx + dy * vy) / goal_dist < .82:
            continue
        x, y = pose.x + step_yards * dx, pose.y + step_yards * dy
        if corridor_distance(x, y) <= .65 and hypot(goal['x']-x, goal['y']-y) < goal_dist:
            return action
    return None
