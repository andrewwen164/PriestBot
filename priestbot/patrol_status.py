"""Explicit saved-route versus enabled-patrol diagnostics."""
from __future__ import annotations

def patrol_startup_diagnostic(config) -> str:
    """State the actual mode, not just whether a route is saved.

    A recorded route is not an opt-in to move the character. Reporting that
    distinction before the worker starts prevents a disabled route from
    appearing to be a stuck A/B navigation loop.
    """
    route = getattr(config, 'patrol_route', None)
    saved = isinstance(route, dict) and route.get('mode') == 'ping_pong' and bool(route.get('points'))
    enabled = bool(getattr(config, 'enable_patrol', False))
    if saved and not enabled:
        return ('PATROL OFF: saved A <-> B route is NOT enabled. Stationary Tab/360 '
                'surveys will repeat instead of walking. In Setup & Tools, check '
                '"Enable patrol after camera/Tab scan" and save settings.')
    if not enabled:
        return 'PATROL OFF: stationary search mode; no active recorded route.'
    if not saved:
        return 'PATROL SETUP ERROR: enabled but no saved A <-> B route.'
    if not getattr(config, 'enable_movement', False):
        return 'PATROL SETUP ERROR: movement is disabled.'
    if not getattr(config, 'enable_vision_approach', False):
        return 'PATROL SETUP ERROR: selected-target vision is disabled.'
    if getattr(config, 'telemetry_source', '') != 'addon':
        return 'PATROL SETUP ERROR: PriestBridge addon telemetry is required.'
    if getattr(config, 'input_mode', '') != 'foreground':
        return 'PATROL SETUP ERROR: foreground WoW input is required.'
    from .patrol import validate_route
    if not validate_route(route, getattr(config, 'patrol_radius_yards', 25.0)):
        return 'PATROL SETUP ERROR: saved A <-> B route is invalid.'
    return (f'PATROL ON: saved A <-> B trail, {len(route["points"])} nodes; '
            'returning to route after each 360-degree search.')

