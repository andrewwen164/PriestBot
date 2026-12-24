"""Decode PriestBridge addon-drawn native status bars from a screenshot.

This does NOT read WoW process memory or the game network. Forever secret values
may be displayed by the native StatusBar UI without being readable by Lua.
The pixel decoder uses the displayed bars and a three-block visual sentinel.

Fail closed if the sentinel is missing or obscured, or if a bar's content doesn't
match the expected color/track palette. The panel can be anywhere on screen.
"""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np
from .engine import Observation


class BridgeNotFound(RuntimeError):
    pass


@dataclass(frozen=True)
class BridgeReading:
    observation: Observation
    marker_x: int
    marker_y: int
    scale: float
    layout: str = 'normal'


def _marker_pixel(rgb, x, y, color):
    if x < 0 or y < 0 or y >= rgb.shape[0] or x >= rgb.shape[1]:
        return False
    r, g, b = [int(v) for v in rgb[y, x, :3]]
    if color == 'magenta':
        return r >= 225 and b >= 225 and g < 55
    if color == 'cyan':
        return g >= 225 and b >= 225 and r < 55
    if color == 'yellow':
        return r >= 225 and g >= 225 and b < 55
    return False


def _find_marker(rgb: np.ndarray):
    magenta = (rgb[:, :, 0] >= 225) & (rgb[:, :, 1] < 55) & (rgb[:, :, 2] >= 225)
    ys, xs = np.nonzero(magenta)
    if not len(xs):
        raise BridgeNotFound('PriestBridge marker not visible. Is /pb show enabled?')
    # v0.14: examine every horizontal magenta RUN, not a sparse sample of
    # magenta pixels. Effects or other UI elements can create tens of thousands
    # of magenta pixels; the previous len(xs)//500 stride could jump entirely
    # over the real 12x12 sentinel on an otherwise valid screenshot.
    starts = magenta.copy()
    starts[:, 1:] &= ~magenta[:, :-1]
    ys, xs = np.nonzero(starts)
    # Vectorized prefilter: the marker has at least seven magenta pixels in a
    # row, so discard isolated spell particles before entering Python loops.
    possible = (xs + 6) < magenta.shape[1]
    possible &= magenta[ys, np.minimum(xs + 6, magenta.shape[1] - 1)]
    attempted = set()
    for y, x in zip(ys[possible], xs[possible]):
        x, y = int(x), int(y)
        left = x
        while left > 0 and magenta[y, left - 1]:
            left -= 1
        right = x
        while right + 1 < magenta.shape[1] and magenta[y, right + 1]:
            right += 1
        width = right - left + 1
        if not 7 <= width <= 72:
            continue
        cx = left + width // 2
        top = y
        while top > 0 and magenta[top - 1, cx]:
            top -= 1
        bottom = y
        while bottom + 1 < magenta.shape[0] and magenta[bottom + 1, cx]:
            bottom += 1
        height = bottom - top + 1
        if not (7 <= height <= 72 and .78 <= height / width <= 1.28):
            continue
        if (left, top) in attempted:
            continue
        attempted.add((left, top))
        # Marker width alone is unreliable under fractional UI scaling: the
        # outer magenta pixel can be interpolated below the color threshold.
        # The separation between the *centers* of the magenta and yellow
        # sentinels is 32 UI units and is much more stable.
        coarse_scale = width / 12.0
        center_y = top + round(6 * coarse_scale)
        if not (_marker_pixel(rgb, left + round(22 * coarse_scale), center_y, 'cyan')
                and _marker_pixel(rgb, left + round(38 * coarse_scale), center_y, 'yellow')):
            continue
        scan_end = min(rgb.shape[1], left + round(48 * coarse_scale) + 12)
        row = rgb[center_y, left:scan_end, :3]
        if len(row) < 35:
            continue
        mr, mg, mb = row[:, 0], row[:, 1], row[:, 2]
        yellow = np.flatnonzero((mr >= 225) & (mg >= 225) & (mb < 55))
        if len(yellow) < 5:
            continue
        marker_mid = (width - 1) / 2
        yellow_mid = (float(yellow[0]) + float(yellow[-1])) / 2
        scale = (yellow_mid - marker_mid) / 32
        if not (.75 * coarse_scale <= scale <= 1.25 * coarse_scale):
            continue
        if (_marker_pixel(rgb, left + round(6 * scale), center_y, 'magenta')
                and _marker_pixel(rgb, left + round(22 * scale), center_y, 'cyan')
                and _marker_pixel(rgb, left + round(38 * scale), center_y, 'yellow')):
            return left, top, scale
    raise BridgeNotFound('Found colored pixels but no valid PriestBridge marker.')


def _fraction(rgb: np.ndarray, x: int, top: int, scale: float, bar_y: int, kind: str,
              compact: bool = False):
    width = round(160 * scale)
    y = top + round((bar_y + (1 if compact else 4)) * scale)
    # Check two internal rows. Using the fill interior avoids top/bottom anti-aliasing.
    samples = []
    for dy in (0, max(1, round((1 if compact else 3) * scale))):
        yy = y + dy
        if x < 0 or yy < 0 or yy >= rgb.shape[0] or x + width > rgb.shape[1]:
            raise BridgeNotFound('PriestBridge panel is partly off-screen.')
        samples.append(rgb[yy, x:x+width, :3])
    colors = np.mean(np.stack(samples, axis=0).astype(np.float32), axis=0)
    r, g, b = colors[:, 0], colors[:, 1], colors[:, 2]
    if kind == 'health':
        filled = (g >= 160) & (r <= 80) & (b <= 80)
    elif kind == 'mana':
        filled = (b >= 165) & (r <= 80) & (g >= 55) & (g <= 170)
    else:
        filled = (r >= 160) & (g <= 80) & (b <= 80)
    dark = (r <= 70) & (g <= 70) & (b <= 70)
    classification = filled | dark
    if float(np.mean(classification)) < .90:
        raise BridgeNotFound(f'{kind} bar is covered, scaled incorrectly, or rendered differently.')
    # One contiguous fill, followed by dark track; do not mistake arbitrary UI content for a bar.
    frac = float(np.mean(filled))
    if not (0.0 <= frac <= 1.0):
        raise BridgeNotFound(f'{kind} bar returned invalid fill value.')
    return frac


def _status(rgb: np.ndarray, x: int, y: int, scale: float):
    """Decode optional v0.7 signal pixels. Return None values for v0.6 addons."""
    def sample(px, size):
        sx, sy = x + round((px + size / 2) * scale), y + round(4 * scale)
        if sy < 0 or sy >= rgb.shape[0] or sx < 0 or sx >= rgb.shape[1]:
            raise BridgeNotFound('PriestBridge status strip partially off-screen.')
        return tuple(int(v) for v in rgb[sy, sx, :3])
    # A unique teal version marker distinguishes new signal reporting from
    # harmless empty/black UI pixels in the original v0.6 addon.
    r,g,b=sample(48,8)
    if not (r < 70 and 145 <= g <= 255 and 40 <= b <= 160):
        return None, None, None
    r,g,b=sample(60,10)
    if g > 180 and r < 90 and b < 90:
        casting=True
    elif 50 <= r <= 120 and 50 <= g <= 120 and 50 <= b <= 120:
        casting=False
    else:
        raise BridgeNotFound('Unrecognized casting-status color in PriestBridge.')
    r,g,b=sample(76,10)
    if r > 175 and 65 <= g <= 190 and b < 70:
        err='range'
    elif r > 125 and b > 170 and g < 80:
        err='los'
    elif r < 70 and 145 <= g <= 225 and b > 235:
        err='facing'
    elif r > 175 and g < 70 and b < 70:
        err='failed'
    elif r > 200 and g > 200 and b < 65:
        err='pain_resist'
    elif r > 200 and 95 <= g <= 160 and 135 <= b <= 210:
        err='cooldown'
    elif 50 <= r <= 120 and 50 <= g <= 120 and 50 <= b <= 120:
        err=None
    else:
        raise BridgeNotFound('Unrecognized spell-error color in PriestBridge.')
    seq=0
    for i, px in enumerate((96,108,120,132)):
        r,g,b=sample(px,8)
        if r >= 200 and g >= 200 and b >= 200:
            seq |= (1 << i)
        elif not (35 <= r <= 105 and 35 <= g <= 105 and 35 <= b <= 105):
            raise BridgeNotFound('Unrecognized event counter colors in PriestBridge.')
    return casting, err, seq




def _v08(rgb: np.ndarray, x: int, y: int, scale: float, row_y: int = 84):
    """Read v0.8 aura/success strip and optional v0.25.4 self-buff sidecar."""
    def sample(px, size=8):
        sx = x + round((px + size/2) * scale)
        sy = y + round((row_y + 4) * scale)
        if sx < 0 or sy < 0 or sy >= rgb.shape[0] or sx >= rgb.shape[1]:
            raise BridgeNotFound('PriestBridge v0.8 row clipped by screen')
        return tuple(int(v) for v in rgb[sy, sx, :3])

    # A v0.6/v0.7 root frame ends above y84 and has no new protocol marker.
    # A random pixel outside their panel must not accidentally enable v0.8.
    r,g,b = sample(0,8)
    if not (r < 65 and 135 <= g <= 215 and 135 <= b <= 215):
        return None,None,None,None,None,None,None

    def aura(px):
        r,g,b = sample(px,10)
        if g >= 190 and r < 75 and b < 75:
            return 'present'
        if r > 195 and g < 70 and b < 70:
            return 'absent'
        if r > 190 and 120 <= g <= 220 and b < 70:
            return 'estimated'
        if 40 <= r <= 120 and 40 <= g <= 120 and 40 <= b <= 120:
            return 'unknown'
        raise BridgeNotFound('Unrecognized aura status in PriestBridge v0.8')

    shield = aura(16)
    pain = aura(32)
    r,g,b = sample(48,10)
    if g >= 190 and r < 75 and b < 75: last='shield'
    elif r >= 195 and b >= 195 and g < 75: last='pain'
    elif r >= 195 and b >= 195 and g >= 195: last='smite'
    elif r >= 195 and 90 <= g <= 165 and b < 75: last='mind_blast'
    elif g >= 195 and b >= 195 and r < 75: last='heal'
    elif r < 75 and 95 <= g <= 160 and b >= 195: last='renew'
    elif r < 75 and 170 <= g <= 235 and 45 <= b <= 110: last='fortitude'
    elif 95 <= r <= 155 and 95 <= g <= 155 and b >= 195: last='inner_fire'
    elif 40 <= r <= 120 and 40 <= g <= 120 and 40 <= b <= 120: last=None
    else: raise BridgeNotFound('Unrecognized success spell indicator')

    def bits(xs, counter_name):
        """Read each bit from several central pixels, not one fragile pixel.

        WoW's UI scaling may interpolate a pixel near a texture boundary.  The
        patch is strictly inside the 8-unit tile; genuinely unexpected colors
        still invalidate telemetry instead of silently changing the sequence.
        """
        value = 0
        for i, px in enumerate(xs):
            sx = x + round((px + 4) * scale)
            sy = y + round((row_y + 4) * scale)
            radius = max(1, min(3, round(1.5 * scale)))
            if (sx - radius < 0 or sy - radius < 0 or
                    sx + radius >= rgb.shape[1] or sy + radius >= rgb.shape[0]):
                raise BridgeNotFound(f'PriestBridge {counter_name} counter clipped by screen')
            patch = rgb[sy-radius:sy+radius+1, sx-radius:sx+radius+1, :3]
            r, g, b = (int(v) for v in np.median(patch.reshape(-1, 3), axis=0))
            # Both palette colors are neutral gray; reject unrelated UI colors.
            neutral = max(r, g, b) - min(r, g, b) <= 30
            if neutral and min(r, g, b) >= 185:
                value |= 1 << i
            elif not (neutral and 25 <= min(r, g, b) and max(r, g, b) <= 125):
                raise BridgeNotFound(
                    f'Unrecognized v0.8 {counter_name} counter bit {i+1} '
                    f'at ({sx}, {sy}): RGB=({r},{g},{b}), scale={scale:.3f}. '
                    'Check that the entire PriestBridge panel is unobstructed.'
                )
        return value
    success_seq = bits((64,76,88,100), 'success')
    target_seq = bits((112,124,136,148), 'target')
    # This marker is absent on older installed addon builds. Do not interpret
    # arbitrary pixels behind the old 160-wide panel as missing buffs.
    r,g,b = sample(160,8)
    has_buff_sidecar = (20 <= r <= 85 and 120 <= g <= 190 and 185 <= b <= 255)
    fortitude = aura(176) if has_buff_sidecar else None
    inner_fire = aura(192) if has_buff_sidecar else None
    return shield,pain,last,success_seq,target_seq,fortitude,inner_fire

def _target_state(rgb: np.ndarray, x: int, y: int, scale: float, row_y: int):
    """Optional additive v0.26 target existence/death flags.

    Version marker gates interpretation of pixels (old addons report None).
    Unknown secret/unavailable flags remain None, never False.
    """
    def sample(px):
        sx = x + round((px + 4) * scale)
        sy = y + round((row_y + 4) * scale)
        if sx < 0 or sy < 0 or sx >= rgb.shape[1] or sy >= rgb.shape[0]:
            return None  # marker absent in earlier/smaller legacy panels
        return tuple(int(v) for v in rgb[sy, sx, :3])
    marker = sample(212)
    if marker is None:
        return None, None
    r, g, b = marker
    if not (r < 65 and 120 <= g <= 210 and b >= 205):
        return None, None
    def flag(px):
        value = sample(px)
        if value is None:
            raise BridgeNotFound('PriestBridge target-state flags clipped')
        r, g, b = value
        if g >= 190 and r < 75 and b < 75:
            return True
        if r >= 190 and g < 75 and b < 75:
            return False
        if 40 <= r <= 120 and 40 <= g <= 120 and 40 <= b <= 120:
            return None
        raise BridgeNotFound('Unrecognized PriestBridge target-state color')
    exists, dead = flag(224), flag(236)
    if exists is not True and dead is not None:
        raise BridgeNotFound('Contradictory PriestBridge target-state flags')
    return exists, dead


def _pull_ranges(rgb: np.ndarray, x: int, y: int, scale: float, row_y: int):
    """Read v0.28 optional opener range checks (True/False/unknown)."""
    def sample(px):
        sx = x + round((px + 4) * scale)
        sy = y + round((row_y + 4) * scale)
        if sx < 0 or sy < 0 or sx >= rgb.shape[1] or sy >= rgb.shape[0]:
            return None
        return tuple(int(v) for v in rgb[sy, sx, :3])

    marker = sample(248)
    if marker is None or not (marker[0] >= 180 and 65 <= marker[1] <= 150
                              and marker[2] >= 195):
        return None, None, None, None
    values = []
    for px in (260, 272, 284, 296):
        color = sample(px)
        if color is None:
            raise BridgeNotFound('PriestBridge range telemetry partially clipped')
        r,g,b = color
        if g >= 190 and r < 75 and b < 75:
            values.append(True)
        elif r >= 190 and g < 75 and b < 75:
            values.append(False)
        elif 40 <= r <= 120 and 40 <= g <= 120 and 40 <= b <= 120:
            values.append(None)
        else:
            raise BridgeNotFound('Unrecognized PriestBridge spell-range color')
    return tuple(values)


def _mob_counts(rgb: np.ndarray, x: int, y: int, scale: float, row_y: int):
    """Optional v0.31 read-only nameplate threat telemetry (None=unknown)."""
    def pixel(px, size):
        sx = x + round((px + size/2) * scale)
        sy = y + round((row_y + 4) * scale)
        if sx < 0 or sy < 0 or sx >= rgb.shape[1] or sy >= rgb.shape[0]:
            return None
        return tuple(int(v) for v in rgb[sy,sx,:3])
    marker = pixel(316,8)
    if marker is None or not (marker[0] < 65 and 180 <= marker[1] <= 245
                              and 125 <= marker[2] <= 215):
        return None,None,None,None
    values=[]
    for px in (332,348,364,380):
        col = pixel(px,10)
        if col is None:
            raise BridgeNotFound('PriestBridge mob-count row is clipped')
        r,g,b=col
        if 65 <= r <= 120 and 65 <= g <= 120 and 65 <= b <= 120:
            values.append(None)
        elif 170 <= g <= 230 and 40 <= b <= 100 and 10 <= r <= 250:
            approx = int(round((r-24)/14))
            if 0 <= approx <= 15 and abs((24+approx*14)-r) <= 6:
                values.append(approx)
            else:
                raise BridgeNotFound('Invalid mob-count value encoding')
        else:
            raise BridgeNotFound('Unexpected mob-count color')
    # Read-only telemetry is diagnostic, but impossible subset relationships
    # still indicate a corrupted optical strip and must not be trusted.
    for child,parent in ((1,0),(2,1),(3,2)):
        if values[child] is not None and values[parent] is not None and values[child] > values[parent]:
            raise BridgeNotFound('Contradictory PriestBridge mob counts')
    return tuple(values)


def _tap_denied(rgb: np.ndarray, x: int, y: int, scale: float, row_y: int) -> bool | None:
    """Optional v0.31.1 claimed-mob status, with explicit unknown handling."""
    def sample(px, size):
        sx = x + round((px + size / 2) * scale)
        sy = y + round((row_y + 4) * scale)
        if sx < 0 or sy < 0 or sx >= rgb.shape[1] or sy >= rgb.shape[0]:
            return None
        return tuple(int(v) for v in rgb[sy,sx,:3])
    marker = sample(400, 8)
    if marker is None or not (20 <= marker[0] <= 90 and
                              170 <= marker[1] <= 250 and 180 <= marker[2] <= 250):
        return None
    color = sample(412, 10)
    if color is None:
        raise BridgeNotFound('PriestBridge tap-denied tile clipped by screen')
    r,g,b = color
    if g >= 190 and r < 75 and b < 75:
        return True
    if r >= 190 and g < 75 and b < 75:
        return False
    if 40 <= r <= 120 and 40 <= g <= 120 and 40 <= b <= 120:
        return None
    raise BridgeNotFound('Unrecognized PriestBridge tap-denied color')


def _target_attacking(rgb: np.ndarray, x: int, y: int, scale: float, row_y: int) -> bool | None:
    """Optional v0.33.2 selected-target threat evidence; never infer unknown as no."""
    sy=y+round((row_y+4)*scale)
    def sample(px,size):
        sx=x+round((px+size/2)*scale)
        if sx<0 or sy<0 or sx>=rgb.shape[1] or sy>=rgb.shape[0]:
            return None
        return tuple(int(v) for v in rgb[sy,sx,:3])
    marker=sample(524,8)
    if marker is None or not (20<=marker[0]<=85 and 135<=marker[1]<=220
                              and marker[2]>=195):
        return None
    color=sample(536,10)
    if color is None:
        raise BridgeNotFound('Selected-target attacking tile clipped')
    r,g,b=color
    if g>=190 and r<75 and b<75: return True
    if r>=190 and g<75 and b<75: return False
    if 40<=min(r,g,b) and max(r,g,b)<=120 and max(r,g,b)-min(r,g,b)<=25:
        return None
    raise BridgeNotFound('Invalid selected-target attacking tile')


def _well_fed_state(rgb: np.ndarray, x: int, y: int, scale: float, row_y: int):
    """Optional v0.31.6 Well Fed and player-combat flags; old addon -> unknown."""
    def sample(px, size):
        sx = x + round((px + size/2) * scale)
        sy = y + round((row_y + 4) * scale)
        if sx < 0 or sy < 0 or sx >= rgb.shape[1] or sy >= rgb.shape[0]:
            return None
        return tuple(int(v) for v in rgb[sy, sx, :3])
    marker = sample(424, 8)
    if marker is None or not (175 <= marker[0] <= 245 and
                              120 <= marker[1] <= 215 and 15 <= marker[2] <= 90):
        return None, None
    def state(px):
        color = sample(px, 10)
        if color is None:
            raise BridgeNotFound('PriestBridge food telemetry clipped by screen')
        r, g, b = color
        if g >= 190 and r < 75 and b < 75: return True
        if r >= 190 and g < 75 and b < 75: return False
        if 40 <= min(r,g,b) and max(r,g,b) <= 120 and max(r,g,b)-min(r,g,b) <= 25:
            return None
        raise BridgeNotFound('Unrecognized Well Fed/combat signal color')
    fed, combat = state(436), state(452)
    return ('present' if fed is True else 'absent' if fed is False else 'unknown'), combat


def _gcd_state(rgb: np.ndarray, x: int, y: int, scale: float, row_y: int):
    """Optional v0.32 GCD active tile. Missing marker means unknown."""
    def sample(px, size):
        xx = x + round((px + size/2) * scale)
        yy = y + round((row_y+4) * scale)
        if not (0 <= xx < rgb.shape[1] and 0 <= yy < rgb.shape[0]):
            return None
        return tuple(int(v) for v in rgb[yy,xx,:3])
    marker = sample(468,8)
    if marker is None or not (115 <= marker[0] <= 180 and
                              35 <= marker[1] <= 100 and
                              185 <= marker[2] <= 255):
        return None
    color = sample(480,10)
    if color is None:
        raise BridgeNotFound("PriestBridge GCD signal clipped")
    r,g,b = color
    if g >= 190 and r < 75 and b < 75: return True
    if r >= 190 and g < 75 and b < 75: return False
    if 40 <= min(r,g,b) and max(r,g,b) <= 120 and max(r,g,b)-min(r,g,b)<=25:
        return None
    raise BridgeNotFound("Invalid PriestBridge GCD status color")


def _heal_cast_start(rgb: np.ndarray, x: int, y: int, scale: float, row_y: int):
    """Optional spell-specific Heal/Lesser Heal CAST_START telemetry."""
    def sample(px, size):
        xx=x+round((px+size/2)*scale)
        yy=y+round((row_y+4)*scale)
        if not (0<=xx<rgb.shape[1] and 0<=yy<rgb.shape[0]): return None
        return tuple(int(v) for v in rgb[yy,xx,:3])
    marker=sample(496,8)
    if marker is None or not (10<=marker[0]<=80 and 175<=marker[1]<=245
                              and marker[2]>=205): return None
    color=sample(508,10)
    if color is None: raise BridgeNotFound('PriestBridge Heal-cast tile clipped')
    r,g,b=color
    if g>=190 and r<75 and b<75: return True
    if r>=190 and g<75 and b<75: return False
    if 40<=min(r,g,b) and max(r,g,b)<=120 and max(r,g,b)-min(r,g,b)<=25: return "unknown"
    raise BridgeNotFound('Invalid PriestBridge Heal-start status')


def _player_dead_state(rgb: np.ndarray, x: int, y: int, scale: float,
                       compact: bool) -> bool | None:
    """Read explicit player-death status, not an ambiguous empty health bar.

    A missing marker means an older addon; unknown or restricted API readings
    stay None and must never become a false death notification.
    """
    yy = y + round(((64 if compact else 120) + 4) * scale)

    def sample(px: int, size: int):
        xx = x + round((px + size / 2) * scale)
        if not (0 <= xx < rgb.shape[1] and 0 <= yy < rgb.shape[0]):
            return None
        return tuple(int(v) for v in rgb[yy, xx, :3])

    marker = sample(504, 8)
    if marker is None or not (190 <= marker[0] <= 240 and
                              20 <= marker[1] <= 90 and
                              55 <= marker[2] <= 130):
        return None
    pixel = sample(518, 10)
    if pixel is None:
        raise BridgeNotFound('PriestBridge player death signal clipped')
    r, g, b = pixel
    if g >= 190 and r < 75 and b < 75:
        return True
    if r >= 190 and g < 75 and b < 75:
        return False
    if (40 <= min(r, g, b) and max(r, g, b) <= 120 and
            max(r, g, b) - min(r, g, b) <= 25):
        return None
    raise BridgeNotFound('Invalid PriestBridge player death signal')


def _loot_counters(rgb: np.ndarray, x: int, y: int, scale: float, compact: bool):
    """Independent v0.34 LOOT_OPENED/SLOT_CLEARED/CLOSED event counters.

    The separate row latches rapid Auto Loot events that may be missed by the
    low-priority, multiplexed training-data semantic packet stream.
    """
    row_y = 64 if compact else 120
    sy = y + round((row_y + 4) * scale)

    def sample(px: int):
        sx = x + round((px + 4) * scale)
        if not (0 <= sx < rgb.shape[1] and 0 <= sy < rgb.shape[0]):
            return None
        return tuple(int(v) for v in rgb[sy, sx, :3])

    marker = sample(200)
    if marker is None or not (175 <= marker[0] <= 230 and
                              60 <= marker[1] <= 120 and marker[2] < 65):
        return None, None, None  # older addon
    result = []
    for px in (214, 228, 242):
        color = sample(px)
        if color is None:
            raise BridgeNotFound('PriestBridge loot counters clipped')
        r, g, b = color
        value = round((r - 24) / 14)
        if not (0 <= value <= 15 and abs(r - (24 + 14 * value)) <= 7
                and 170 <= g <= 230 and 40 <= b <= 100):
            raise BridgeNotFound('PriestBridge loot counter invalid')
        result.append(int(value))
    return tuple(result)


def _loot_filter(rgb: np.ndarray, x: int, y: int, scale: float, compact: bool):
    """v0.35 policy display. Missing marker means an older addon (fail closed)."""
    yy = y + round(((64 if compact else 120) + 4) * scale)
    def sample(px):
        xx = x + round((px + 4) * scale)
        if not (0 <= xx < rgb.shape[1] and 0 <= yy < rgb.shape[0]):
            return None
        return tuple(int(v) for v in rgb[yy, xx, :3])
    marker = sample(260)
    if marker is None or not (40 <= marker[0] <= 95 and
                              125 <= marker[1] <= 190 and 185 <= marker[2] <= 250):
        return None, None, None
    raw_mask, raw_flags, state, raw_high = sample(274), sample(288), sample(302), sample(316)
    if None in (raw_mask, raw_flags, state, raw_high):
        raise BridgeNotFound('PriestBridge loot policy tiles clipped')
    nibbles=[]
    for color, limit in ((raw_mask,15),(raw_high,3)):
        r,g,b = color
        nibble = round((r - 24)/14)
        if not (0 <= nibble <= limit and abs(r-(24+14*nibble)) <= 7
                and 170 <= g <= 230 and 40 <= b <= 100):
            raise BridgeNotFound('PriestBridge loot quality mask invalid')
        nibbles.append(nibble)
    mask = nibbles[0] + 16*nibbles[1]
    r,g,b = raw_flags
    flags = round((r - 24)/14)
    if not (0 <= flags <= 3 and abs(r-(24+14*flags)) <= 7
            and 170 <= g <= 230 and 40 <= b <= 100):
        raise BridgeNotFound('PriestBridge loot options invalid')
    r,g,b = state
    if g >= 190 and r < 65 and b < 70: status = 'ready'
    elif b >= 205 and g >= 150 and r < 75: status = 'running'
    elif r >= 190 and 95 <= g <= 180 and b < 80: status = 'blocked'
    elif r >= 190 and g < 70 and b < 70: status = 'unsafe'
    elif 40 <= min(r,g,b) and max(r,g,b) <= 120 and max(r,g,b)-min(r,g,b) <= 25:
        status = 'disabled'
    else: raise BridgeNotFound('PriestBridge loot filter state invalid')
    return status, mask, flags


def _loot_whitelist_signature(rgb: np.ndarray, x: int, y: int, scale: float,
                              compact: bool) -> int | None:
    """Read the 16-bit whitelist fingerprint; None means a legacy addon."""
    yy = y + round(((64 if compact else 120) + 4) * scale)
    values = []
    for offset in (330, 344, 358, 372):
        xx = x + round((offset + 4) * scale)
        if not (0 <= xx < rgb.shape[1] and 0 <= yy < rgb.shape[0]):
            return None
        r, g, b = (int(v) for v in rgb[yy, xx, :3])
        if (r, g, b) == (0, 0, 0) and not values:
            return None  # old addon never sent the whitelist extension
        nibble = round((r - 24) / 14)
        if not (0 <= nibble <= 15 and abs(r - (24 + 14 * nibble)) <= 7
                and 170 <= g <= 230 and 40 <= b <= 100):
            raise BridgeNotFound('PriestBridge whitelist signature invalid')
        values.append(nibble)
    return sum(value << (4 * index) for index, value in enumerate(values))




def _patrol_pose(rgb: np.ndarray, x: int, y: int, scale: float, compact: bool):
    """Optional, checksummed position strip; old addons return all unknown.

    12 payload bytes: signed X24, signed Y24 (decimeters), mapID16,
    heading16, sequence8, checksum8. Each tile holds two color nibbles.
    """
    row_y = 52 if compact else 108
    yy = y + round((row_y + 5) * scale)
    def sample(px: int):
        xx = x + round((px + 5) * scale)
        if not (0 <= yy < rgb.shape[0] and 0 <= xx < rgb.shape[1]):
            raise BridgeNotFound('PriestBridge patrol pose row clipped')
        return tuple(int(v) for v in rgb[yy, xx, :3])
    if yy < 0 or yy >= rgb.shape[0] or x + round(8*scale) >= rgb.shape[1]:
        return (None,) * 5
    r,g,b=sample(0)
    if not (20 <= r <= 70 and 170 <= g <= 225 and 70 <= b <= 120):
        return (None,) * 5
    r,g,b=sample(14)
    if 50 <= r <= 120 and 50 <= g <= 120 and 50 <= b <= 120:
        return (None,) * 5
    if not (r < 65 and g > 190 and b < 65):
        raise BridgeNotFound('Invalid patrol position validity tile')
    payload=[]
    for i in range(12):
        r,g,b=sample(14+(i+1)*14)
        if not 195 <= b <= 230:
            raise BridgeNotFound('Invalid patrol byte blue marker')
        low=round(r*15/255)
        high=round(g*15/255)
        if abs(r - round(low*255/15)) > 9 or abs(g - round(high*255/15)) > 9:
            raise BridgeNotFound('Invalid patrol byte color')
        payload.append(high*16+low)
    if sum(payload[:-1]) % 256 != payload[-1]:
        raise BridgeNotFound('Patrol pose checksum mismatch')
    def signed24(pos):
        n=payload[pos] + 256*payload[pos+1] + 65536*payload[pos+2]
        return (n - 16777216 if n >= 8388608 else n) / 10.0
    x_pos=signed24(0)
    y_pos=signed24(3)
    map_id=payload[6]+256*payload[7]
    facing=(payload[8]+256*payload[9])*6.283185307179586/65536
    return x_pos,y_pos,map_id,facing,payload[10]


def decode_bridge(rgb: np.ndarray) -> BridgeReading:
    if rgb.ndim != 3 or rgb.shape[2] < 3:
        raise ValueError('RGB image expected')
    x, y, scale = _find_marker(rgb)
    # A unique compact-only marker guards against silently interpreting an
    # incomplete/new layout as the normal protocol.
    sx, sy = x + round(160 * scale), y + round(4 * scale)
    compact = (0 <= sx < rgb.shape[1] and 0 <= sy < rgb.shape[0]
               and 15 <= int(rgb[sy, sx, 0]) <= 70
               and 185 <= int(rgb[sy, sx, 1]) <= 255
               and 65 <= int(rgb[sy, sx, 2]) <= 145)
    ys = (14, 21, 28) if compact else (20, 40, 60)
    hp = _fraction(rgb, x, y, scale, ys[0], 'health', compact)
    mana = _fraction(rgb, x, y, scale, ys[1], 'mana', compact)
    target_hp = _fraction(rgb, x, y, scale, ys[2], 'target', compact)
    casting, err, seq = _status(rgb, x, y, scale)
    shield,pain,success,success_seq,target_seq,fortitude,inner_fire = _v08(rgb,x,y,scale,37 if compact else 84)
    exists, dead = _target_state(rgb, x, y, scale, 37 if compact else 84)
    mb_range, pain_range, smite_range, shoot_range = _pull_ranges(rgb, x, y, scale, 37 if compact else 84)
    visible, engaged, attacking, near8 = _mob_counts(rgb, x, y, scale, 37 if compact else 84)
    tap_denied = _tap_denied(rgb, x, y, scale, 37 if compact else 84)
    target_attacking = _target_attacking(rgb, x, y, scale, 37 if compact else 84)
    well_fed, in_combat = _well_fed_state(rgb, x, y, scale, 37 if compact else 84)
    gcd_active = _gcd_state(rgb, x, y, scale, 37 if compact else 84)
    heal_casting = _heal_cast_start(rgb, x, y, scale, 37 if compact else 84)
    player_dead = _player_dead_state(rgb, x, y, scale, compact)
    wx,wy,wmap,wface,wtick = _patrol_pose(rgb, x, y, scale, compact)
    loot_open,loot_slot,loot_close = _loot_counters(rgb, x, y, scale, compact)
    loot_filter_state, loot_filter_mask, loot_filter_flags = _loot_filter(rgb, x, y, scale, compact)
    whitelist_sig = (_loot_whitelist_signature(rgb, x, y, scale, compact)
                     if loot_filter_state is not None else None)
    obs = Observation(hp, mana, target_hp, casting, err, seq,
                      shield, pain, success, success_seq, target_seq,
                      fortitude, inner_fire, exists, dead,
                      mind_blast_range=mb_range, pain_range=pain_range,
                      smite_range=smite_range, shoot_range=shoot_range,
                      mobs_visible=visible, mobs_engaged=engaged,
                      mobs_attacking=attacking, mobs_near8=near8,
                      tap_denied=tap_denied, well_fed_aura=well_fed,
                      target_attacking=target_attacking,
                      player_in_combat=in_combat, gcd_active=gcd_active, heal_casting=heal_casting,
                      player_world_x=wx, player_world_y=wy,
                      player_world_map=wmap, player_world_facing=wface,
                      position_tick=wtick,
                      loot_open_seq=loot_open, loot_slot_seq=loot_slot,
                      loot_close_seq=loot_close,
                      loot_filter_state=loot_filter_state,
                      loot_filter_mask=loot_filter_mask,
                      loot_filter_flags=loot_filter_flags,
                      loot_filter_whitelist_sig=whitelist_sig,
                      player_dead=player_dead)
    return BridgeReading(obs, x, y, scale, 'compact' if compact else 'normal')


def monitor_bridge(sct) -> BridgeReading:
    desktop = sct.monitors[0]  # full virtual desktop; supports negative monitor coordinates
    shot = sct.grab(desktop)
    arr = np.asarray(shot)[:, :, [2, 1, 0]]
    reading = decode_bridge(arr)
    return BridgeReading(reading.observation,
                         reading.marker_x + desktop['left'],
                         reading.marker_y + desktop['top'], reading.scale,
                         reading.layout)


def describe_last_marker(sct, x: int, y: int, scale: float) -> str:
    """On a fault, sample only prior sentinel pixels, never save a screenshot.

    Pure diagnostic evidence: the old marker may have moved, become obscured,
    or failed to render. This does NOT weaken the normal fail-closed decoder.
    """
    width = max(1, round(45 * scale))
    height = max(1, round(11 * scale))
    shot = np.asarray(sct.grab({'left': x, 'top': y, 'width': width, 'height': height}))
    cy = min(height - 1, round(6 * scale))
    samples = []
    for label, center in (('M', 6), ('C', 22), ('Y', 38)):
        cx = min(width - 1, round(center * scale))
        b, g, r = (int(v) for v in shot[cy, cx, :3])
        samples.append(f'{label}=({r},{g},{b})')
    return 'Last-known marker samples ' + ' '.join(samples)
