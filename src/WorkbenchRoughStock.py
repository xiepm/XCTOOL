"""Stock left by a verified rough/finish pair. Never change the raw blank or a source template."""
import math


def finite(x):
    return type(x) in (int, float) and math.isfinite(x)


def valid(x):
    # Small legacy and finishing allowances are not the new bulk preset.
    return finite(x) and (.05 <= x <= .5 or 1. <= x <= 2.)


def choices(cfg):
    """Automatic V9 pairs with a separate D6 finish and IPW only.

    The old UI preset of .2 is the thin-stock alternative. Non-default
    requests are binding. Do not increase either ae or ap to fit a reserve.
    """
    amount = cfg.get('finish_allowance')
    if not valid(amount):
        raise ValueError('分刀余量应为 1–2 mm，薄余量工艺为 0.05–0.5 mm')
    auto = cfg.get('automatic') is True and amount == .2
    if not auto and amount < 1.:
        return (amount,)
    cap = (cfg.get('depth_per_cut'), cfg.get('stepover'), .4*6.)
    target = 1. if auto else amount
    if not all(finite(x) and x >= target for x in cap):
        if auto and all(finite(x) and x > 0 for x in cap):
            return (amount,)
        raise ValueError('开粗留量超出后续精刀的层深或步距，需分层精修')
    return (target, amount) if auto else (amount,)


def channel(cfg, radius, sizes):
    """Require positive radial lead. Prefer reserve, then the largest proven rougher."""
    for amount in choices(cfg):
        for size in sorted(sizes, reverse=True):
            if size/2 + amount + 1.e-5 < radius:
                # On a through-width fillet the reserve acts radially. Avoid
                # aligning the offset with the original block extension.
                # Keep the existing thin-stock increment only where it fits
                # inside the effective D6 finish stepover. Never raise ap.
                if (amount == 1. and cfg.get('automatic') is True and cfg['finish_allowance'] == .2
                        and finite(cfg.get('stock_side')) and abs(cfg['stock_side']-amount)<1.e-5):
                    extra = amount+cfg['finish_allowance']
                    if extra <= min(.4*6.,cfg['stepover']) and size/2+extra+1.e-5 < radius:
                        return extra, size
                return amount, size
    raise ValueError('没有满足圆角、留量和行程的独立 V9 流道粗刀')


# The nominal stays at the shop target. Compare the exported slope as a
# measurement and check the drop per revolution independently on replay.
CHANNEL_DEG = 2.


def channel_helix(stock, diameter, ap):
    """Only on the open-channel V9 rougher in simulation.

    Bound pitch using a full tool diameter as an upper bound on the
    centreline orbit. NX readback and the actual sweep check it again.
    """
    if (valid(stock) and stock>=1. and finite(diameter) and diameter in (6.,8.)
            and finite(ap) and math.pi*diameter*math.tan(math.radians(2.)) <= ap):
        return CHANNEL_DEG
    return 1.


def label(amount):
    return '开粗留量' if amount >= 1. else '薄余量（未用 1–2 mm）'


def opposed(cfg, job):
    """Avoid coincident auto-block and cutter offsets at intersecting exits.

    Keep an explicit request binding. A through shoulder that exits onto
    a rear terrace needs a positive finish reserve on the front, even if
    the stock was supplied with a flush bottom. Do not move the datum.
    """
    amounts = choices(cfg)
    if (job.get('strategy') == 'opposed' and job.get('large') and job.get('rear_faces')
            and cfg.get('automatic') is True and cfg['finish_allowance'] == .2
            and all(finite(cfg.get(k)) and cfg[k] >= .4 for k in ('stepover','depth_per_cut'))):
        return (.4, .2)
    return amounts
