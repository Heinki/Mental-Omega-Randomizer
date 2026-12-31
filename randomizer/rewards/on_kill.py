"""Configuration for single-stack, player-only on-kill buffs."""

from randomizer.config.static import load_static_config
from randomizer.config.schema import StaticConfigError


def _load_variants():
    variants = {}
    attackers = set()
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
        weapons = variant.get('attackers')
        if not isinstance(weapons, dict) or not weapons:
            raise StaticConfigError(f'No reviewed attackers for {buff_id}')
        normalized = {}
        for source, pairs in weapons.items():
            if (not isinstance(source, str) or not source or not isinstance(pairs, dict)
                    or not pairs or any(not isinstance(weapon, str) or not weapon
                        or not isinstance(warhead, str) or not warhead
                        for weapon, warhead in pairs.items())):
                raise StaticConfigError(f'Invalid weapon review for {buff_id}')
            source = source.upper()
            if source in attackers:
                raise StaticConfigError(f'Multiple on-kill variants for {source}')
            attackers.add(source)
            normalized[source] = {weapon.upper(): wh.upper() for weapon, wh in pairs.items()}
        overrides = variant.get('spawn_overrides', {})
        if not isinstance(overrides, dict) or any(
            not isinstance(key, str) or not isinstance(value, str)
            for key, value in overrides.items()
        ):
            raise StaticConfigError(f'Invalid spawn overrides for {buff_id}')
        variants[buff_id] = {
            **variant, 'attackers': normalized, 'spawn_overrides': overrides,
        }
    return variants


ON_KILL_VARIANTS = _load_variants()
ON_KILL_BUFF_TYPES = frozenset(ON_KILL_VARIANTS)


def on_kill_buff_definitions():
    return tuple({
        'id': variant['id'], 'name': variant['name'],
        'setting_label': variant['setting_label'],
        'description': variant['description'], 'requires_weapons': True,
        'requires_clone': True, 'default_weight': variant['default_weight'],
    } for variant in ON_KILL_VARIANTS.values() if variant['enabled'])


def on_kill_variant(buff_type, unit_id):
    variant = ON_KILL_VARIANTS.get(buff_type)
    if variant and variant['enabled'] and unit_id.upper() in variant['attackers']:
        return variant
    return None


def on_kill_spawn_unit(owner_family, attacker_id):
    """Use the launch owner's Tier 1 ground infantry, then attacker faction."""
    roster = load_static_config('tier_one.json')['role_units']['ground_infantry']
    family = str(owner_family or '').strip().lower()
    family_choice = roster.get(family)
    if isinstance(family_choice, list) and family_choice:
        return str(family_choice[0]).upper()
    # Reviewed attacker types remain the reliable faction signal when the map
    # has no uniquely resolved player house or its family is not recognized.
    source = str(attacker_id or '').strip().upper()
    return source if source in {str(value[0]).upper() for value in roster.values()} else ''
