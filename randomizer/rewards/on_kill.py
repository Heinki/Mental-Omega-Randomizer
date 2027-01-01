"""Configuration for single-stack, player-only on-kill buffs."""

from randomizer.config.static import load_static_config
from randomizer.config.schema import StaticConfigError


def _load_variants():
    variants = {}
    for variant in load_static_config('rewards/on_kill.json')['variants']:
        if not isinstance(variant, dict):
            raise StaticConfigError('On-kill variants must be objects')
        required_strings = ('id', 'name', 'setting_label', 'description',
                            'victims', 'spawn_unit', 'spawn_art')
        if any(not isinstance(variant.get(key), str) or not variant[key].strip()
               for key in required_strings):
            raise StaticConfigError('On-kill variant has missing metadata')
        buff_id = variant['id']
        if (buff_id in variants or not isinstance(variant.get('enabled'), bool)
                or variant['victims'] != 'infantry'
                or type(variant.get('default_weight')) is not int
                or not 0 <= variant['default_weight'] <= 100):
            raise StaticConfigError(f'Invalid on-kill variant: {buff_id}')
        variants[buff_id] = variant
    return variants


ON_KILL_VARIANTS = _load_variants()
ON_KILL_BUFF_TYPES = frozenset(ON_KILL_VARIANTS)


def eligible_on_kill_warhead(weapon_values, resolve_section):
    """Return a damaging weapon's warhead when it can accept a kill effect."""
    weapon = {
        key.casefold(): str(value).partition(';')[0].strip()
        for key, value in weapon_values.items()
    }
    try:
        damage = float(weapon.get('damage', 0))
    except (TypeError, ValueError):
        return None
    warhead_id = weapon.get('warhead', '')
    if (
        not weapon.get('projectile') or not warhead_id or not damage > 0
        or weapon.get('spawner', '').casefold() in {'true', 'yes', '1'}
    ):
        return None
    warhead = resolve_section(warhead_id)
    fields = {
        key.casefold(): str(value).partition(';')[0].strip().casefold()
        for key, value in warhead.items()
    }
    if (
        not fields.get('verses')
        or fields.get('affectsenemies', 'yes') in {'no', 'false', '0'}
        or fields.get('infdeathanim', '') not in {'', 'none', '<none>'}
        or fields.get('infdeath', '0') in {'8', '9', '10'}
    ):
        return None
    return warhead


def on_kill_buff_definitions():
    return tuple({
        'id': variant['id'], 'name': variant['name'],
        'setting_label': variant['setting_label'],
        'description': variant['description'], 'requires_weapons': True,
        'requires_clone': True, 'default_weight': variant['default_weight'],
        'requires_weapon_stat': 'damage',
    } for variant in ON_KILL_VARIANTS.values() if variant['enabled'])


ON_KILL_SPAWN_UNITS = {
    family: unit_id.upper()
    for family, (unit_id, _) in
    load_static_config('tier_one.json')['role_units']['ground_infantry'].items()
}


def on_kill_spawn_unit(owner_family, attacker_factions, attacker_id):
    roster = ON_KILL_SPAWN_UNITS
    if owner_family in roster:
        return roster[owner_family]
    for faction in attacker_factions:
        if faction.lower() in roster:
            return roster[faction.lower()]
    return attacker_id if attacker_id in roster.values() else None
