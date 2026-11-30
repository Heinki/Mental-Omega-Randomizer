"""Apply Shop run modifiers to isolated player clone sections."""

from randomizer.config.tuning import stacking_multiplier
from randomizer.rewards.catalogue import (
    BUFF_TARGETS,
    ENGINEER_UNIT_IDS,
    NAVAL_UNIT_IDS,
)


_COMBAT_CATEGORIES = frozenset({'infantry', 'units', 'aircraft'})
_MOBILE_TYPE_LISTS = ('InfantryTypes', 'VehicleTypes', 'AircraftTypes')
_TECHNO_TYPE_LISTS = (*_MOBILE_TYPE_LISTS, 'BuildingTypes')
_WEAPON_REFERENCE_FIELDS = frozenset({
    'primary', 'secondary', 'elite', 'eliteprimary', 'elitesecondary',
    'deathweapon', 'explosion',
})


def is_shop_combat_unit(unit_id):
    target = BUFF_TARGETS.get(unit_id, {})
    return (
        target.get('category') in _COMBAT_CATEGORIES
        and unit_id not in ENGINEER_UNIT_IDS
        and any(
            (weapon.get('damage') or 0) > 0
            for weapon in (target.get('weapons') or {}).values()
        )
    )


def _key(values, requested):
    requested = requested.casefold()
    return next(
        (key for key in values if str(key).casefold() == requested),
        None,
    )


def _number(values, requested, fallback):
    key = _key(values, requested)
    try:
        return float(values[key]) if key is not None else float(fallback)
    except (TypeError, ValueError):
        return float(fallback)


def _set_number(values, requested, value, *, integer=False):
    key = _key(values, requested) or requested
    if integer:
        values[key] = str(max(1, int(round(value))))
    else:
        rendered = f'{float(value):.6f}'.rstrip('0').rstrip('.')
        values[key] = rendered or '0'


def apply_shop_clone_restrictions(
    rule_sections, handled_by_unit, installed_sections, settings,
):
    """Block only human production clones; preserve native AI/script types."""
    blocked = set(settings.get('shop_production_restrictions') or ())
    if not blocked:
        return ()
    infantry_ids = {
        str(type_id).upper()
        for sections in (installed_sections, rule_sections)
        for type_id in sections.get('InfantryTypes', {}).values()
    }
    touched = []
    for source_id, details in handled_by_unit.items():
        source_id = str(source_id).upper()
        source_values = installed_sections.get(source_id, {})
        clone_id = str((details or {}).get('clone_id') or '')
        clone_values = rule_sections.get(clone_id, {})
        values = dict(source_values)
        values.update(clone_values)
        get = lambda key: str(values.get(_key(values, key), '')).strip().lower()
        category = str(BUFF_TARGETS.get(source_id, {}).get('category') or '')
        if source_id in infantry_ids or clone_id.upper() in infantry_ids:
            category = 'infantry'
        flying = get('MovementZone') == 'fly' or get('JumpJet') == 'yes'
        # Hover infantry (Yuri Prime, Libra, Dunerider) can cross water but
        # still belong to infantry production. Locomotion never makes them
        # naval units; the infantry restriction must remain their only gate.
        naval = category != 'infantry' and (
            source_id in NAVAL_UNIT_IDS
            or get('Naval') == 'yes'
            or get('WaterBound') == 'yes'
            # Flying jumpjet units such as Buzzard also use Hover speed.
            or (get('SpeedType') == 'hover' and not flying)
            or get('MovementZone') in {'amphibious', 'amphibiousdestroyer'}
        )
        factory = get('Factory')
        denied = (
            naval and 'naval' in blocked
            or category == 'infantry' and 'infantry' in blocked
            or category == 'aircraft' and 'aircraft' in blocked
            or category == 'units' and (
                'naval' in blocked if naval else 'vehicles' in blocked
            )
            or factory == 'infantrytype' and 'infantry' in blocked
            or factory == 'aircrafttype' and 'aircraft' in blocked
            or factory in {'unittype', 'vesseltype'} and (
                'naval' in blocked if naval else 'vehicles' in blocked
            )
        )
        if not denied:
            continue
        for candidate in dict.fromkeys(
            (details or {}).get('clone_ids') or (clone_id,)
        ):
            candidate = str(candidate)
            if candidate in rule_sections:
                rule_sections[candidate]['TechLevel'] = '-1'
                touched.append(candidate)
    return tuple(touched)


def apply_shop_clone_modifiers(rule_sections, handled_by_unit, settings):
    """Compose run modifiers after normal Shop buff clone calculation."""
    damage_factor = float(settings.get('shop_player_damage_percent', 1.0))
    armor_factor = float(settings.get('shop_player_armor_percent', 1.0))
    production_factor = float(
        settings.get('shop_production_time_percent', 1.0)
    )
    combat_production_factor = float(
        settings.get('shop_combat_production_time_percent', 1.0)
    )
    cost_factor = float(settings.get('shop_player_cost_percent', 1.0))
    armor_seed_stacks = {
        str(key).upper(): max(0, int(value))
        for key, value in dict(settings.get(
            'shop_modifier_armor_seed_stacks', {}
        )).items()
    }
    damage_seed_stacks = {
        str(key).upper(): max(0, int(value))
        for key, value in dict(settings.get(
            'shop_modifier_damage_seed_stacks', {}
        )).items()
    }
    counts = {
        'damage_weapons': 0,
        'armor_clones': 0,
        'production_clones': 0,
        'cost_clones': 0,
    }
    for source_id, details in handled_by_unit.items():
        clone_id = str((details or {}).get('clone_id') or '')
        clone_values = rule_sections.get(clone_id)
        if not clone_id or clone_values is None:
            continue
        target = BUFF_TARGETS.get(str(source_id).upper(), {})
        category = str(target.get('category') or '')

        if armor_factor != 1.0:
            base_strength = target.get('strength', 1)
            current = _number(clone_values, 'Strength', base_strength)
            # active_launch_rewards adds one Armor stack solely to guarantee
            # an isolated clone. Remove that seed stack, then apply the run
            # tradeoff to the fully buffed value.
            existing_stacks = armor_seed_stacks.get(str(source_id).upper())
            correction = armor_factor
            if existing_stacks is not None:
                correction *= (
                    stacking_multiplier('armor', existing_stacks + 1)
                    / stacking_multiplier('armor', existing_stacks)
                )
            _set_number(
                clone_values, 'Strength', current * correction, integer=True
            )
            counts['armor_clones'] += 1

        combined_production = production_factor
        if (
            combat_production_factor != 1.0
            and is_shop_combat_unit(str(source_id).upper())
        ):
            combined_production *= combat_production_factor
        if combined_production != 1.0:
            current = _number(clone_values, 'BuildTimeMultiplier', 1.0)
            _set_number(
                clone_values,
                'BuildTimeMultiplier',
                current * combined_production,
            )
            counts['production_clones'] += 1

        if cost_factor != 1.0 and category in _COMBAT_CATEGORIES:
            current = _number(clone_values, 'Cost', target.get('cost', 1))
            _set_number(clone_values, 'Cost', current * cost_factor, integer=True)
            counts['cost_clones'] += 1

        if damage_factor != 1.0:
            existing_stacks = damage_seed_stacks.get(str(source_id).upper())
            correction = damage_factor
            if existing_stacks is not None:
                correction *= (
                    stacking_multiplier('damage', existing_stacks)
                    / stacking_multiplier('damage', existing_stacks + 1)
                )
            for weapon_clone_id in dict(
                (details or {}).get('weapon_clone_ids') or {}
            ).values():
                weapon_values = rule_sections.get(str(weapon_clone_id), {})
                damage_key = _key(weapon_values, 'Damage')
                if damage_key is None:
                    continue
                try:
                    current = float(weapon_values[damage_key])
                except (TypeError, ValueError):
                    continue
                # Negative damage heals/repairs. Preserve its sign while
                # scaling the magnitude, including clone-seed correction.
                # Zero-damage utility weapons must stay at zero.
                if current == 0:
                    continue
                sign = -1 if current < 0 else 1
                weapon_values[damage_key] = str(
                    sign * max(1, int(round(abs(current) * correction)))
                )
                counts['damage_weapons'] += 1
    return counts


def _registered_ids(installed_sections, map_sections, rule_sections, list_name):
    values = []
    for source in (installed_sections, map_sections, rule_sections):
        values.extend((source.get(list_name) or {}).values())
    return tuple(dict.fromkeys(
        str(value).strip() for value in values if str(value).strip()
    ))


def _effective_values(section_id, installed_sections, map_sections, rule_sections):
    values = {}
    keys = {}
    for source in (installed_sections, map_sections, rule_sections):
        for key, value in source.get(section_id, {}).items():
            # INI keys are case-insensitive, including map/clone overrides.
            effective_key = keys.setdefault(str(key).casefold(), key)
            values[effective_key] = value
    return values


def _uses_suicide_primary(values, installed_sections, map_sections, rule_sections):
    """Preserve the engine's primary death blast only for suicide weapons."""
    primary = str(values.get(_key(values, 'Primary'), '')).strip()
    elite = str(values.get(_key(values, 'ElitePrimary'), '')).strip()
    if not elite or elite.casefold() in {'none', '<none>'}:
        elite = primary
    for weapon_id in dict.fromkeys((primary, elite)):
        weapon = _effective_values(
            weapon_id, installed_sections, map_sections, rule_sections
        )
        if str(weapon.get(_key(weapon, 'Suicide'), '')).strip().casefold() not in {
            'yes', 'true', '1',
        }:
            return False
    return True


def apply_shop_global_modifiers(
    rule_sections,
    source_lines,
    installed_sections,
    settings,
):
    """Apply intentionally global Shop chaos modifiers to registered types."""
    from randomizer.maps.ini import all_section_value_maps

    demolition = bool(settings.get('shop_demolition_charges', 0))
    melee = bool(settings.get('shop_melee_fighters', 0))
    one_health = bool(settings.get('shop_one_shot_one_kill', 0))
    if not any((demolition, melee, one_health)):
        return {'technos': 0, 'weapons': 0}

    map_sections = all_section_value_maps(source_lines)
    touched_technos = set()
    touched_weapons = set()
    mobile_ids = {
        type_id
        for list_name in _MOBILE_TYPE_LISTS
        for type_id in _registered_ids(
            installed_sections, map_sections, rule_sections, list_name
        )
    }
    techno_ids = {
        type_id
        for list_name in _TECHNO_TYPE_LISTS
        for type_id in _registered_ids(
            installed_sections, map_sections, rule_sections, list_name
        )
    }

    if demolition:
        death_weapons = {
            'InfantryTypes': 'InfantryDeathWeapon',
            'VehicleTypes': 'UnitDeathWeapon',
            'AircraftTypes': 'AircraftDeathWeapon',
        }
        for list_name, death_weapon in death_weapons.items():
            for type_id in _registered_ids(
                installed_sections, map_sections, rule_sections, list_name
            ):
                values = _effective_values(
                    type_id, installed_sections, map_sections, rule_sections
                )
                death_key = _key(values, 'DeathWeapon')
                if str(values.get(death_key, '')).strip().casefold() in {
                    '', 'none', '<none>',
                }:
                    # Demo trucks intentionally use their current primary
                    # (including elite/buffed clones) as the death weapon.
                    if _uses_suicide_primary(
                        values, installed_sections, map_sections, rule_sections
                    ):
                        continue
                    # Explodes falls back to the current primary weapon.
                    # Temporal/spawner/control weapons cannot safely fire
                    # from a dying unit (ABOTTLE: TemporalClass::Fire).
                    rule_sections.setdefault(type_id, {})[
                        death_key or 'DeathWeapon'
                    ] = death_weapon
        for type_id in mobile_ids:
            rule_sections.setdefault(type_id, {})['Explodes'] = 'yes'
            touched_technos.add(type_id)
    if one_health:
        for type_id in techno_ids:
            rule_sections.setdefault(type_id, {})['Strength'] = '1'
            touched_technos.add(type_id)

    if melee:
        weapon_users = set(mobile_ids)
        for building_id in _registered_ids(
            installed_sections, map_sections, rule_sections, 'BuildingTypes'
        ):
            values = _effective_values(
                building_id, installed_sections, map_sections, rule_sections
            )
            defense_key = _key(values, 'IsBaseDefense')
            if str(values.get(defense_key, '')).casefold() in {
                'yes', 'true', '1',
            }:
                weapon_users.add(building_id)
        for type_id in weapon_users:
            values = _effective_values(
                type_id, installed_sections, map_sections, rule_sections
            )
            for key, value in values.items():
                lowered = str(key).casefold()
                if (
                    lowered not in _WEAPON_REFERENCE_FIELDS
                    and not lowered.startswith('weapon')
                    and not lowered.startswith('eliteweapon')
                ):
                    continue
                weapon_id = str(value).strip()
                if (
                    not weapon_id
                    or _key(_effective_values(
                        weapon_id,
                        installed_sections,
                        map_sections,
                        rule_sections,
                    ), 'Damage') is None
                ):
                    continue
                weapon_values = rule_sections.setdefault(weapon_id, {})
                weapon_values['Range'] = '2.35'
                weapon_values['MinimumRange'] = '0'
                touched_weapons.add(weapon_id)

    return {
        'technos': len(touched_technos),
        'weapons': len(touched_weapons),
    }
