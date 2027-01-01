"""Player weapon clones, native variants, and veterancy rules."""

from ._shared import (
    BUFF_TARGETS,
    MAX_COUNTRY_VETERAN_VALUE_LENGTH,
    SHARED_WEAPON_USER_IDS,
    WEAPON_STAT_BUFF_TYPES,
    all_section_value_maps,
    build_unit_usage_index,
    comma_items,
    house_category_suffix,
    map_house_records,
    parse_action_groups,
    player_controlled_houses,
    player_house_from_map,
    resolve_configured_helper_houses,
    section_lines,
    section_value_map_preserve,
    stacking_amount,
    stacking_multiplier,
    techno_type_possible_houses,
    unique_in_order,
    unit_usage_houses,
    unsafe_country_houses,
)
from .buff_values import (
    _active_direct_buff_counts,
    apply_unit_buff_value,
    apply_weapon_buff_value,
    unit_reload_timing_values,
)
from .clone_references import (
    _standalone_clone_values_from_maps,
    _target_with_effective_unit_stats,
)
from .base import (
    _value_case_insensitive,
    format_multiplier,
    merge_unique_csv_bounded,
    parse_float,
)
from randomizer.config.tuning import BUFF_EFFECTS, stacked_weapon_rof
from randomizer.rewards.definitions import PROTECTION_BUFF_TYPES

SPECIAL_WEAPON_EFFECT_BUFF_TYPES = frozenset({
    'suppressive_fire', 'armor_shredder', 'emp_ammunition',
    'cryogenic_ammunition', 'cryogenic_ammunition_upgrade',
})
SPECIAL_WEAPON_EFFECT_WEAPON_IDS = frozenset({
    'M60', 'M60E', 'M1CARBINE', 'M1CARBINEE',
})


def reviewed_weapon_effects(weapon_id, counts):
    """Return active special effects for the reviewed direct ground guns."""
    if str(weapon_id).upper() not in SPECIAL_WEAPON_EFFECT_WEAPON_IDS:
        return ()
    return tuple(sorted(
        buff_type
        for buff_type in SPECIAL_WEAPON_EFFECT_BUFF_TYPES
        if int(counts.get(buff_type, 0) or 0) > 0
    ))


def reviewed_weapon_cycle(effect_types):
    """Return the normal firing interval and longest on-hit effect window."""
    config = BUFF_EFFECTS['weapon_effects']
    if not set(effect_types).intersection({
        'emp_ammunition', 'cryogenic_ammunition',
        'cryogenic_ammunition_upgrade',
    }):
        return 0, 0
    window = max(
        int(config[effect].get('cap', config[effect]['duration']))
        for effect in effect_types
    )
    return max(int(config['minimum_rof']), window + 1), window


def apply_reviewed_weapon_rate_floor(weapon_values, effect_types, reload_count=0):
    """Apply Reload to the recovery time between instances of an effect."""
    normal_rof, window = reviewed_weapon_cycle(effect_types)
    if not normal_rof:
        return False
    minimum_rof = window + stacked_weapon_rof(normal_rof - window, reload_count)
    current_rof = parse_float(
        _value_case_insensitive(weapon_values, 'ROF', 0), 0
    )
    if current_rof <= 0 or current_rof >= minimum_rof:
        return False
    for key in list(weapon_values):
        if str(key).lower() == 'rof':
            weapon_values.pop(key)
    weapon_values['ROF'] = str(int(minimum_rof))
    return True


def apply_reviewed_weapon_warhead_effects(warhead_values, effect_types):
    """Apply short, private, stack-safe effects to a cloned native warhead."""
    config = BUFF_EFFECTS['weapon_effects']
    attach_durations = []
    for buff_type in effect_types:
        effect = config[buff_type]
        if buff_type == 'suppressive_fire':
            warhead_values['AttachEffect.FirepowerMultiplier'] = str(
                effect['firepower_multiplier']
            )
            attach_durations.append(int(effect['duration']))
        elif buff_type == 'armor_shredder':
            warhead_values['AttachEffect.ArmorMultiplier'] = str(
                effect['armor_multiplier']
            )
            attach_durations.append(int(effect['duration']))
        elif buff_type == 'emp_ammunition':
            warhead_values['EMP.Duration'] = str(effect['duration'])
            warhead_values['EMP.Cap'] = str(effect['cap'])
        else:
            attach_durations.append(int(effect['duration']))
    cryogenic_types = set(effect_types).intersection({
        'cryogenic_ammunition', 'cryogenic_ammunition_upgrade',
    })
    if cryogenic_types:
        warhead_values['AttachEffect.SpeedMultiplier'] = str(min(
            float(config[buff_type]['speed_multiplier'])
            for buff_type in cryogenic_types
        ))
    if attach_durations:
        warhead_values['AttachEffect.Duration'] = str(max(attach_durations))
    warhead_values['AffectsAllies'] = 'no'
    warhead_values['AffectsEnemies'] = 'yes'
    return bool(effect_types)


def reviewed_weapon_effect_is_effective(
    buff_type,
    weapon_values,
    warhead_values,
    effect_types,
    source_warhead,
    clone_weapon_id,
    registered_weapon_ids,
    registered_warhead_ids,
):
    """Verify a private weapon/warhead pair contains one requested effect."""
    if buff_type not in effect_types:
        return False
    weapon = {str(key).lower(): value for key, value in weapon_values.items()}
    warhead = {str(key).lower(): value for key, value in warhead_values.items()}
    clone_warhead = str(weapon.get('warhead') or '').strip().casefold()
    if not clone_warhead or clone_warhead == str(source_warhead).strip().casefold():
        return False
    if str(clone_weapon_id).upper() not in registered_weapon_ids:
        return False
    if clone_warhead.upper() not in registered_warhead_ids:
        return False
    if str(warhead.get('affectsallies', '')).strip().casefold() not in {
        'no', 'false', '0',
    } or str(warhead.get('affectsenemies', '')).strip().casefold() not in {
        'yes', 'true', '1',
    }:
        return False
    config = BUFF_EFFECTS['weapon_effects']
    if buff_type == 'suppressive_fire':
        effect_field = 'attacheffect.firepowermultiplier'
        expected = float(config[buff_type]['firepower_multiplier'])
    elif buff_type == 'armor_shredder':
        effect_field = 'attacheffect.armormultiplier'
        expected = float(config[buff_type]['armor_multiplier'])
    elif buff_type in {
        'cryogenic_ammunition', 'cryogenic_ammunition_upgrade',
    }:
        effect_field = 'attacheffect.speedmultiplier'
        expected = min(
            float(config[item]['speed_multiplier'])
            for item in effect_types
            if item in {
                'cryogenic_ammunition', 'cryogenic_ammunition_upgrade',
            }
        )
    else:
        effect_field = 'emp.duration'
        expected = float(config[buff_type]['duration'])
    try:
        actual = float(str(warhead.get(effect_field, '')).strip())
    except (TypeError, ValueError):
        return False
    if actual != expected:
        return False
    attach_types = set(effect_types).intersection({
        'suppressive_fire', 'armor_shredder', 'cryogenic_ammunition',
        'cryogenic_ammunition_upgrade',
    })
    if attach_types:
        expected_duration = max(
            int(config[item]['duration']) for item in attach_types
        )
        try:
            actual_duration = float(
                str(warhead.get('attacheffect.duration', '')).strip()
            )
        except (TypeError, ValueError):
            return False
        if actual_duration != expected_duration:
            return False
    if buff_type == 'emp_ammunition':
        try:
            actual_cap = float(str(warhead.get('emp.cap', '')).strip())
        except (TypeError, ValueError):
            return False
        if actual_cap != float(config[buff_type]['cap']):
            return False
    if buff_type in {
        'emp_ammunition', 'cryogenic_ammunition',
        'cryogenic_ammunition_upgrade',
    }:
        try:
            actual_rof = float(str(weapon.get('rof', '')).strip())
        except (TypeError, ValueError):
            return False
        _, window = reviewed_weapon_cycle(effect_types)
        if actual_rof <= window:
            return False
    return True


def spawned_missile_range_guard_rules(target, range_count):
    """Extend one reviewed spawned missile by its launcher's range gain."""
    support = (target or {}).get('spawned_missile_range_support')
    if not support or int(range_count) <= 0:
        return {}
    guard_range = float(support['base_guard_range']) + stacking_amount(
        'range', range_count
    )
    return {
        str(support['missile_id']): {
            'GuardRange': format_multiplier(guard_range),
        },
    }


def unit_weapon_buff_rules(
    lines,
    rewards,
    installed_sections=None,
    native_map_sections=None,
    configured_helper_houses=(),
    require_unlocked_access=True,
    additional_unlocked_tech_ids=None,
    share_basic_equivalent_buffs=False,
    unit_specific_mode=False,
    clone_handled=None,
    excluded_unit_ids=(),
    excluded_player_houses=(),
):
    """Apply direct buffs only when their global type is safe for friendly houses.

    TechnoType and WeaponType values are global in the engine. Player and
    explicitly configured helper houses participate; any buff whose affected
    unit type or shared weapon is also used by an enemy is skipped.
    """
    installed_sections = installed_sections or {}
    native_map_sections = native_map_sections or {}
    installed_by_lower = {
        str(section).lower(): section for section in installed_sections
    }
    native_by_lower = {
        str(section).lower(): section for section in native_map_sections
    }
    sections = all_section_value_maps(lines)
    sections_by_lower = {
        str(name).lower(): values for name, values in sections.items()
    }
    records = map_house_records(lines, sections=sections)
    player_house = player_house_from_map(lines, records=records)
    if not player_house:
        return ({}, [], [])

    excluded_house_names = {
        str(house or '').lower() for house in excluded_player_houses
    }
    player_houses = [
        house
        for house in (
            player_controlled_houses(lines, records=records) or [player_house]
        )
        if house.lower() not in excluded_house_names
    ]
    helper_houses, _ = resolve_configured_helper_houses(
        records,
        configured_helper_houses,
        player_houses,
    )
    allowed_names = []
    for house in unique_in_order(player_houses + helper_houses):
        record = records.get(house, {})
        if not record:
            record = records.get(house + ' House', {})
        allowed_names.append(house)
        allowed_names.append(house.replace(' House', ''))
        if not house.lower().endswith(' house'):
            allowed_names.append(house + ' House')
        if record.get('country'):
            allowed_names.append(record['country'])
    allowed_houses = {name.lower() for name in allowed_names if name}
    usage_index = build_unit_usage_index(lines)
    possible_house_cache = {}

    def possible_native_houses(unit_id, effective_values=None):
        unit_upper = str(unit_id).upper()
        if unit_upper in possible_house_cache:
            return possible_house_cache[unit_upper]
        if effective_values is None:
            installed_name = installed_by_lower.get(unit_upper.lower())
            native_name = native_by_lower.get(unit_upper.lower())
            effective_values = _standalone_clone_values_from_maps(
                installed_sections.get(installed_name, {})
                if installed_name else {},
                native_map_sections.get(
                    unit_upper, native_map_sections.get(native_name, {}),
                ),
            )
        possible = set(techno_type_possible_houses(
            lines,
            effective_values,
            records=records,
            sections=sections,
            sections_by_lower=sections_by_lower,
        ))
        possible_house_cache[unit_upper] = possible
        return possible

    counts_by_unit = _active_direct_buff_counts(
        rewards,
        require_unlocked_access=require_unlocked_access,
        additional_unlocked_tech_ids=additional_unlocked_tech_ids,
        share_basic_equivalent_buffs=share_basic_equivalent_buffs,
        unit_specific_mode=unit_specific_mode,
    )
    for unit_id in {
        str(unit_id or '').upper() for unit_id in excluded_unit_ids
    }:
        counts_by_unit.pop(unit_id, None)
    clone_handled = {
        str(unit_id).upper(): values
        for unit_id, values in (clone_handled or {}).items()
    }

    rule_sections = {}
    applied_units = []
    skipped_units = []
    for unit_id, counts in counts_by_unit.items():
        handled = clone_handled.get(unit_id.upper(), {})
        handled_unit_types = set(handled.get('unit_buff_types', ()))
        handled_weapon_ids = {
            str(weapon).upper() for weapon in handled.get('weapon_ids', ())
        }
        range_applied = 'range' in set(
            handled.get('clone_weapon_buff_types', ())
        )
        target = BUFF_TARGETS.get(unit_id, {})
        installed_name = installed_by_lower.get(unit_id.lower())
        native_name = native_by_lower.get(unit_id.lower())
        effective_values = _standalone_clone_values_from_maps(
            installed_sections.get(installed_name, {})
            if installed_name else {},
            native_map_sections.get(
                unit_id, native_map_sections.get(native_name, {}),
            ),
        )
        unsafe_unit_houses = sorted({
            house
            for house in (
                unit_usage_houses(lines, unit_id, usage_index)
                | possible_native_houses(unit_id, effective_values)
            )
            if house.lower() not in allowed_houses
        })

        applied = False
        direct_types = (
            set(counts) - WEAPON_STAT_BUFF_TYPES - handled_unit_types
        )
        if unsafe_unit_houses and direct_types:
            skipped_units.append(
                f'{target.get("label", unit_id)} ({", ".join(unsafe_unit_houses)})'
            )
        elif direct_types:
            unit_values = rule_sections.setdefault(unit_id, {})
            effective_target = _target_with_effective_unit_stats(
                target,
                effective_values,
            )
            if 'passenger_capacity' in direct_types:
                # Native mission transports can deliberately override their
                # installed cargo/capture capacity. Add earned slots to that
                # authored value instead of replacing it from the installed
                # reward snapshot (ASOMNIA's Chrono Prison uses 24).
                authored_passengers = _value_case_insensitive(
                    section_value_map_preserve(lines, unit_id),
                    'Passengers',
                )
                if authored_passengers is not None:
                    try:
                        effective_target = dict(effective_target)
                        effective_target['passengers'] = int(
                            float(str(authored_passengers).strip())
                        )
                    except (TypeError, ValueError):
                        effective_target = _target_with_effective_unit_stats(
                            target,
                            effective_values,
                        )
            for buff_type in (
                'health', 'armor', 'sight', 'ammo', 'storage', 'income',
                'passenger_capacity', 'initial_passenger',
                'open_topped', 'self_healing', 'self_healing_cap',
                'self_healing_rate', 'cloak', 'sensors', 'cost',
                'speed', 'psychic_resistance', 'emp_shielding',
                'unstoppable_infantry',
                'toxic_adaptation',
            ):
                if buff_type in direct_types and apply_unit_buff_value(
                    unit_values,
                    effective_target,
                    buff_type,
                    counts[buff_type],
                ):
                    applied = True
            if not unit_values:
                rule_sections.pop(unit_id, None)

        weapon_buff_types = WEAPON_STAT_BUFF_TYPES.intersection(counts)
        if 'reload' in weapon_buff_types and 'reload' not in handled_unit_types:
            timings = unit_reload_timing_values(
                effective_values, target, counts['reload'],
            )
            if timings and unsafe_unit_houses:
                skipped_units.append(
                    f'{target.get("label", unit_id)} firing cycle '
                    f'({", ".join(unsafe_unit_houses)})'
                )
            elif timings:
                rule_sections.setdefault(unit_id, {}).update(timings)
                applied = True
        if weapon_buff_types:
            for weapon, base_stats in target.get('weapons', {}).items():
                if weapon.upper() in handled_weapon_ids:
                    continue
                weapon_users = SHARED_WEAPON_USER_IDS.get(weapon.upper(), {unit_id})
                unsafe_weapon_houses = sorted({
                    house
                    for weapon_user in weapon_users
                    for house in (
                        unit_usage_houses(lines, weapon_user, usage_index)
                        | possible_native_houses(weapon_user)
                    )
                    if house.lower() not in allowed_houses
                })
                if unsafe_weapon_houses:
                    skipped_units.append(
                        f'{target.get("label", unit_id)} / {weapon} '
                        f'({", ".join(unsafe_weapon_houses)})'
                    )
                    continue
                weapon_values = {}
                for buff_type in ('damage', 'range', 'reload', 'mind_control'):
                    if buff_type in weapon_buff_types:
                        if (
                            buff_type == 'damage'
                            and weapon.upper() in target.get('mind_control_weapons', {})
                        ):
                            continue
                        if (
                            buff_type == 'mind_control'
                            and weapon.upper() not in target.get('mind_control_weapons', {})
                        ):
                            continue
                        buff_applied = apply_weapon_buff_value(
                            weapon_values,
                            base_stats,
                            buff_type,
                            counts[buff_type],
                        )
                        applied = buff_applied or applied
                        if buff_type == 'range' and buff_applied:
                            range_applied = True
                if not weapon_values:
                    continue
                rule_sections.setdefault(weapon, {}).update(weapon_values)
        missile_range_rules = spawned_missile_range_guard_rules(
            target,
            counts.get('range', 0) if range_applied else 0,
        )
        for missile_id, support_values in missile_range_rules.items():
            missile_values = rule_sections.setdefault(missile_id, {})
            missile_values['GuardRange'] = format_multiplier(max(
                parse_float(support_values.get('GuardRange'), 0),
                parse_float(missile_values.get('GuardRange'), 0),
            ))
            applied = True
        if 'damage' in weapon_buff_types and target.get('special_damage_fields'):
            if unsafe_unit_houses:
                skipped_units.append(
                    f'{target.get("label", unit_id)} / spawned missile damage '
                    f'({", ".join(unsafe_unit_houses)})'
                )
            else:
                multiplier = stacking_multiplier('damage', counts['damage'])
                general_values = rule_sections.setdefault('General', {})
                for field, base_damage in target['special_damage_fields'].items():
                    general_values[field] = str(
                        max(base_damage + 1, int(round(base_damage * multiplier)))
                    )
                applied = True
        if applied:
            applied_units.append(target.get('label', unit_id))

    return (
        rule_sections,
        unique_in_order(applied_units),
        unique_in_order(skipped_units),
    )

def native_variant_unit_buff_rules(
    rewards,
    installed_sections,
    native_map_sections,
    source_unit_id,
    native_unit_ids,
    require_unlocked_access=True,
    additional_unlocked_tech_ids=None,
    share_basic_equivalent_buffs=False,
    unit_specific_mode=False,
):
    """Apply one earned unit's buffs to native scripted mission variants.

    Some campaign heroes convert through several exact TechnoType IDs and use
    native-type existence events. Cloning those IDs breaks the conversion and
    loss chain. This keeps every authored identity, applies direct stats from
    each mission base, and buffs each variant's map-local primary weapon.
    """
    source_unit_id = str(source_unit_id or '').upper()
    target = BUFF_TARGETS.get(source_unit_id, {})
    if not target:
        return {}, []
    installed_sections = installed_sections or {}
    native_map_sections = native_map_sections or {}
    counts = _active_direct_buff_counts(
        rewards,
        require_unlocked_access=require_unlocked_access,
        additional_unlocked_tech_ids=additional_unlocked_tech_ids,
        share_basic_equivalent_buffs=share_basic_equivalent_buffs,
        unit_specific_mode=unit_specific_mode,
    ).get(source_unit_id, {})
    # These identities are mission-spawned/scripted by definition. Cloaking
    # them can make player-controlled heroes invisible and unselectable when
    # no other friendly unit reveals their cell. A separately buildable player
    # clone, when present, remains eligible for the earned cloak reward.
    counts = {
        buff_type: count
        for buff_type, count in counts.items()
        if buff_type != 'cloak'
    }
    if not counts:
        return {}, []

    installed_by_lower = {
        str(section).lower(): section for section in (installed_sections or {})
    }
    native_by_lower = {
        str(section).lower(): section for section in (native_map_sections or {})
    }
    rule_sections = {}
    applied_ids = []
    weapon_ids = []
    missing = object()

    for native_unit_id in unique_in_order(
        str(item or '').upper() for item in native_unit_ids if item
    ):
        installed_name = installed_by_lower.get(native_unit_id.lower())
        native_name = native_by_lower.get(native_unit_id.lower())
        base_values = _standalone_clone_values_from_maps(
            installed_sections.get(installed_name, {}) if installed_name else {},
            native_map_sections.get(
                native_unit_id, native_map_sections.get(native_name, {}),
            ),
        )
        if not base_values:
            continue
        effective_target = _target_with_effective_unit_stats(target, base_values)
        identity_target = BUFF_TARGETS.get(native_unit_id, target)
        updated_values = dict(base_values)
        reload_timings = unit_reload_timing_values(
            base_values, target, counts.get('reload', 0),
        )
        updated_values.update(reload_timings)
        applied = bool(reload_timings)
        for buff_type in (
            'health', 'armor', 'sight', 'ammo', 'storage', 'income',
            'passenger_capacity', 'initial_passenger',
            'open_topped', 'self_healing', 'self_healing_cap',
            'self_healing_rate', 'cloak', 'sensors', 'production',
            'cost', 'speed', 'psychic_resistance', 'emp_shielding',
            'unstoppable_infantry',
            'toxic_adaptation',
        ):
            if buff_type in counts:
                buff_target = (
                    identity_target
                    if buff_type in PROTECTION_BUFF_TYPES
                    else effective_target
                )
                applied = (
                    apply_unit_buff_value(
                        updated_values,
                        buff_target,
                        buff_type,
                        counts[buff_type],
                    )
                    or applied
                )
        if applied:
            changed_values = {}
            for key, value in updated_values.items():
                original = _value_case_insensitive(base_values, key, missing)
                if original is missing or str(original) != str(value):
                    changed_values[key] = value
            if changed_values:
                rule_sections[native_unit_id] = changed_values
                applied_ids.append(native_unit_id)

        for key, weapon_id in base_values.items():
            if str(key).lower() not in {'primary', 'eliteprimary'}:
                continue
            weapon_id = str(weapon_id or '').strip()
            if weapon_id and weapon_id.lower() not in {'none', '<none>'}:
                weapon_ids.append(weapon_id)

    weapon_buff_types = WEAPON_STAT_BUFF_TYPES.intersection(counts)
    for weapon_id in unique_in_order(weapon_ids):
        installed_name = installed_by_lower.get(weapon_id.lower())
        native_name = native_by_lower.get(weapon_id.lower())
        base_values = _standalone_clone_values_from_maps(
            installed_sections.get(installed_name, {}) if installed_name else {},
            native_map_sections.get(native_name, {}) if native_name else {},
        )
        if not base_values:
            continue
        base_stats = {
            'damage': parse_float(
                _value_case_insensitive(base_values, 'Damage', 0), 0
            ),
            'range': parse_float(
                _value_case_insensitive(base_values, 'Range', 0), 0
            ),
            'rof': parse_float(
                _value_case_insensitive(base_values, 'ROF', 0), 0
            ),
        }
        weapon_values = {}
        for buff_type in ('damage', 'range', 'reload', 'mind_control'):
            if buff_type in weapon_buff_types:
                if (
                    buff_type == 'damage'
                    and weapon_id.upper() in target.get('mind_control_weapons', {})
                ):
                    continue
                if (
                    buff_type == 'mind_control'
                    and weapon_id.upper() not in target.get('mind_control_weapons', {})
                ):
                    continue
                apply_weapon_buff_value(
                    weapon_values,
                    base_stats,
                    buff_type,
                    counts[buff_type],
                )
        if weapon_values:
            rule_sections.setdefault(weapon_id, {}).update(weapon_values)

    return rule_sections, applied_ids

def native_variant_veterancy_rules(
    lines,
    source_unit_id,
    native_unit_ids,
    source_clone_id='',
    configured_helper_houses=(),
    excluded_player_houses=(),
):
    """Extend an earned native-unit veterancy entry to scripted variants.

    Country Veteran* lists are the engine mechanism that promotes freshly
    created units.  Mission variants such as AHAMARTIA's ATANY keep exact
    identities for loss and respawn triggers, so they cannot inherit a cloned
    TANY identity. Only extend a list that already contains the earned source
    or its isolated player clone; this preserves the normal country-safety
    decision made earlier. Clone rewriting runs before this pass and normally
    substitutes the source ID, so checking only the native source skips variants.
    """
    source_unit_id = str(source_unit_id or '').upper()
    target = BUFF_TARGETS.get(source_unit_id, {})
    category = target.get('category')
    if category not in {'infantry', 'units', 'aircraft', 'defenses'}:
        return {}, []
    suffix = (
        'Buildings'
        if category == 'defenses'
        else house_category_suffix(target)
    )
    field = f'Veteran{suffix}'
    variants = unique_in_order(
        str(unit_id or '').upper() for unit_id in native_unit_ids if unit_id
    )
    if not variants:
        return {}, []
    earned_ids = {
        unit_id
        for unit_id in (
            source_unit_id,
            str(source_clone_id or '').upper(),
        )
        if unit_id
    }

    records = map_house_records(lines)
    excluded_names = {
        str(house or '').lower() for house in excluded_player_houses
    }
    player_houses = [
        house
        for house in player_controlled_houses(lines, records=records)
        if house.lower() not in excluded_names
    ]
    helper_houses, _ = resolve_configured_helper_houses(
        records,
        configured_helper_houses,
        player_houses,
    )
    allowed_houses = unique_in_order(player_houses + helper_houses)
    countries = unique_in_order(
        str(records.get(house, {}).get('country') or house.replace(' House', ''))
        for house in player_houses
        if house
    )
    rules = {}
    applied = []
    for country in countries:
        # A CountryType Veteran* field affects every inheriting House. Never
        # add native mission identities when an active enemy or neutral House
        # shares that country, even if the player's isolated clone is present.
        if unsafe_country_houses(
            lines,
            country,
            allowed_houses,
            records=records,
        ):
            continue
        current = str(
            _value_case_insensitive(
                section_value_map_preserve(lines, country), field, ''
            )
            or ''
        )
        current_ids = {item.upper() for item in comma_items(current)}
        if earned_ids.isdisjoint(current_ids):
            continue
        updated = merge_unique_csv_bounded(
            current,
            variants,
            MAX_COUNTRY_VETERAN_VALUE_LENGTH,
        )
        if updated == current:
            continue
        rules.setdefault(country, {})[field] = updated
        applied.extend(
            unit_id for unit_id in variants if unit_id not in current_ids
        )
    return rules, unique_in_order(applied)

def scripted_reinforcement_veterancy_rules(
    lines,
    veteran_unit_ids,
    configured_helper_houses=(),
    excluded_player_houses=(),
):
    """Promote eligible player reinforcement teams without widening rewards.

    Actions 7, 80, and 107 force every created member to the TeamType's
    VeteranLevel, overriding Country Veteran* lists. Set VeteranLevel=2 only
    when every TaskForce member has earned veterancy; mixed teams containing
    any unearned or nontrainable identity remain authored.
    """
    veteran_unit_ids = {
        str(unit_id or '').upper()
        for unit_id in veteran_unit_ids
        if unit_id
    }
    if not veteran_unit_ids:
        return {}, []

    sections = all_section_value_maps(lines)
    sections_by_lower = {
        str(section).lower(): values for section, values in sections.items()
    }
    records = map_house_records(lines, sections=sections)
    excluded = {
        str(house or '').lower() for house in excluded_player_houses
    }
    player_houses = [
        house
        for house in player_controlled_houses(lines, records=records)
        if house.lower() not in excluded
    ]
    helper_houses, _ = resolve_configured_helper_houses(
        records,
        configured_helper_houses,
        player_houses,
    )
    allowed_owners = set()
    for house in unique_in_order(player_houses + helper_houses):
        record = records.get(house, {})
        country = str(record.get('country') or house.replace(' House', ''))
        allowed_owners.update({
            house.lower(),
            house.replace(' House', '').lower(),
            country.lower(),
        })

    known_teams = {
        str(team_id).lower()
        for team_id in sections_by_lower.get('teamtypes', {}).values()
        if team_id
    }
    reinforcement_teams = set()
    for line in section_lines(lines, 'Actions'):
        if '=' not in line:
            continue
        _, groups = parse_action_groups(line.split('=', 1)[1])
        for group in groups:
            if group[0] not in {'7', '80', '107'}:
                continue
            reinforcement_teams.update(
                str(parameter).lower()
                for parameter in group[1:]
                if str(parameter).lower() in known_teams
            )

    rules = {}
    promoted = []
    for team_id in sorted(reinforcement_teams):
        team_values = sections_by_lower.get(team_id, {})
        if str(team_values.get('house', '')).lower() not in allowed_owners:
            continue
        taskforce_id = str(team_values.get('taskforce', '')).lower()
        members = [
            tokens[1].upper()
            for key, value in sections_by_lower.get(taskforce_id, {}).items()
            if str(key).isdigit()
            for tokens in ([item.strip() for item in str(value).split(',')],)
            if len(tokens) >= 2 and tokens[1]
        ]
        if not members or any(
            member not in veteran_unit_ids for member in members
        ):
            continue
        try:
            current_level = int(team_values.get('veteranlevel', 1))
        except (TypeError, ValueError):
            current_level = 1
        if current_level >= 2:
            continue
        rules[team_id] = {'VeteranLevel': '2'}
        promoted.append(team_id)
    return rules, promoted
