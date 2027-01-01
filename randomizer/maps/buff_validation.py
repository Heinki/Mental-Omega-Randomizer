"""Validate that displayed unit buffs produced real generated INI changes."""

from randomizer.rewards.healing import self_healing_metadata
from randomizer.maps.buff_values import (
    _active_direct_buff_counts, unit_reload_timing_values,
)
from randomizer.maps.weapon_buffs import (
    SPECIAL_WEAPON_EFFECT_BUFF_TYPES,
    reviewed_weapon_cycle,
    reviewed_weapon_effect_is_effective,
)
from randomizer.maps.ini import all_section_value_maps
from randomizer.maps.on_kill import on_kill_weapon_is_effective
from randomizer.rewards.on_kill import ON_KILL_BUFF_TYPES
from randomizer.rewards.definitions import PROTECTION_BUFF_TYPES
from randomizer.rewards.catalogue import (
    BUFF_TARGETS,
    canonical_rewards,
    effective_buff_count,
    linked_buff_variant_ids,
)
from randomizer.rewards.rules import buffs_with_unlocked_access


_UNIT_BUFF_FIELDS = {
    'health': ('Strength',),
    'armor': ('Strength',),
    'sight': ('Sight',),
    'ammo': ('Ammo',),
    'storage': ('Storage',),
    'income': ('ProduceCashAmount',),
    'passenger_capacity': ('Passengers',),
    'initial_passenger': ('InitialPayload.Types', 'InitialPayload.Nums'),
    'open_topped': ('OpenTopped',),
    'self_healing_cap': ('SelfHealing.Max',),
    'self_healing_rate': ('SelfHealing.Rate',),
    'cloak': ('Cloakable', 'Cloakable.Stages', 'CloakingSpeed'),
    'sensors': ('Sensors', 'SensorsSight'),
    'psychic_resistance': ('ImmuneToPsionics',),
    'emp_shielding': ('ImmuneToEMP',),
    'toxic_adaptation': ('ImmuneToRadiation',),
    'unstoppable_infantry': ('Crushable', 'OmniCrushResistant'),
    'production': ('BuildTimeMultiplier',),
    'cost': ('Cost',),
    'speed': ('Speed',),
    'build_limit': ('BuildLimit',),
    'building_limit': ('BuildLimit',),
}
_WEAPON_BUFF_FIELDS = {
    'damage': 'Damage',
    'mind_control': 'Damage',
    'range': 'Range',
    'reload': 'ROF',
}


def _lower_values(values):
    return {
        str(key).lower(): value
        for key, value in (values or {}).items()
    }


def _numeric(value):
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _unit_fields_are_effective(
    buff_type,
    values,
    target,
    base_values=None,
    allow_existing=False,
):
    lowered = _lower_values(values)
    base_values = _lower_values(base_values)
    if buff_type == 'self_healing':
        enabled = str(lowered.get('selfhealing', '')).casefold() in {
            'yes', 'true', '1',
        }
        base_enabled = str(base_values.get('selfhealing', '')).casefold() in {
            'yes', 'true', '1',
        }
        if enabled and (allow_existing or not base_enabled):
            return True
        abilities = {
            ability.strip().casefold()
            for ability in str(lowered.get('veteranabilities', '')).split(',')
        }
        base_abilities = {
            ability.strip().casefold()
            for ability in str(base_values.get('veteranabilities', '')).split(',')
        }
        return 'self_heal' in abilities and (
            allow_existing or 'self_heal' not in base_abilities
        )
    if buff_type == 'self_healing_cap':
        if 'selfhealing.max' not in lowered:
            return False
        raw_maximum = str(lowered['selfhealing.max']).strip()
        actual = _numeric(raw_maximum.rstrip('%'))
        if actual is None:
            return False
        if raw_maximum.endswith('%'):
            actual /= 100
        base_caps = (
            self_healing_metadata(base_values, target.get('category'))['self_healing_caps']
            if base_values else target.get('self_healing_caps', (1, 1, 1))
        )
        return actual == 1 and (
            allow_existing or any(cap < 1 for cap in base_caps)
        )
    required = _UNIT_BUFF_FIELDS.get(buff_type, ())
    if not required or any(key.lower() not in lowered for key in required):
        return False
    if buff_type == 'initial_passenger':
        types = str(lowered['initialpayload.types']).upper().split(',')
        tiers = target.get('initial_passenger_types', ())
        # Map generation resolves the chosen native payload to its private
        # clone ID. The contract audit separately checks the exact tier.
        return bool(tiers) and len(types) == 1 and (
            str(lowered['initialpayload.nums']) == '1'
            and str(lowered.get('passengers', '')) == '1'
            and lowered['initialpayload.types'] != base_values.get('initialpayload.types')
        )
    if buff_type == 'psychic_resistance':
        base_immunity = str(base_values.get('immunetopsionics', 'no')).strip().lower()
        return (
            str(lowered['immunetopsionics']).strip().lower() == 'yes'
            and base_immunity not in {'yes', 'true', '1'}
        )
    if buff_type in {'emp_shielding', 'toxic_adaptation'}:
        key = required[0].lower()
        return (
            str(lowered[key]).strip().lower() == 'yes'
            and str(base_values.get(key, 'no')).strip().lower() not in {'yes', 'true', '1'}
        )
    if buff_type == 'unstoppable_infantry':
        crushable = required[0].lower()
        omni = required[1].lower()
        base_uncrushable = (
            str(base_values.get(crushable, 'yes')).strip().casefold()
            in {'no', 'false', '0'}
            and str(base_values.get(omni, 'no')).strip().casefold()
            in {'yes', 'true', '1'}
        )
        return (
            target.get('category') == 'infantry'
            and str(lowered[crushable]).strip().casefold()
            in {'no', 'false', '0'}
            and str(lowered[omni]).strip().casefold() in {'yes', 'true', '1'}
            and (allow_existing or not base_uncrushable)
        )
    if buff_type in {'open_topped', 'cloak', 'sensors'}:
        base_enabled = (
            str(base_values.get(required[0].lower(), 'no')).strip().lower()
            == 'yes'
        )
        if str(lowered[required[0].lower()]).strip().lower() != 'yes':
            return False
        return allow_existing or not base_enabled
    actual = _numeric(lowered[required[0].lower()])
    if actual is None:
        return False
    base_field = {
        'health': 'strength',
        'armor': 'strength',
        'sight': 'sight',
        'ammo': 'ammo',
        'storage': 'storage',
        'income': 'produce_cash_amount',
        'passenger_capacity': 'passengers',
        'cost': 'cost',
        'speed': 'speed',
        'build_limit': 'build_limit',
        'building_limit': 'build_limit',
    }.get(buff_type)
    if buff_type == 'production':
        base = _numeric(base_values.get('buildtimemultiplier', 1))
        return base is not None and 0 < actual < base
    if buff_type == 'speed' and 'jumpjetspeed' in base_values:
        jumpjet_speed = _numeric(lowered.get('jumpjetspeed'))
        base_jumpjet_speed = _numeric(base_values.get('jumpjetspeed'))
        if (
            jumpjet_speed is None or base_jumpjet_speed is None
            or jumpjet_speed <= base_jumpjet_speed
        ):
            return False
    if buff_type == 'self_healing_rate':
        base = _numeric(base_values.get(
            'selfhealing.rate', target.get('self_healing_rate')
        ))
        return base is not None and 0 < actual < base
    base_key = required[0].lower()
    base = _numeric(base_values.get(base_key))
    if base is None:
        base = _numeric(target.get(base_field)) if base_field else None
    if base is None:
        return False
    if buff_type == 'cost':
        return actual < base
    return actual > base


def _weapon_field_is_effective(
    buff_type,
    unit_id,
    details,
    sections,
):
    field = _WEAPON_BUFF_FIELDS[buff_type]
    targets = BUFF_TARGETS.get(unit_id, {}).get('weapons', {})
    target_names = {
        str(weapon_id).upper(): stats
        for weapon_id, stats in targets.items()
    }
    for source_weapon, clone_weapon in (
        details.get('weapon_clone_ids', {}) or {}
    ).items():
        stats = target_names.get(str(source_weapon).upper(), {})
        base_field = (
            'rof' if buff_type == 'reload'
            else 'damage' if buff_type == 'mind_control' else buff_type
        )
        base = _numeric(stats.get(base_field))
        actual = _numeric(
            _lower_values(sections.get(str(clone_weapon), {})).get(
                field.lower()
            )
        )
        if base is None or actual is None:
            continue
        if buff_type == 'reload':
            effects = details.get('weapon_effects_by_id', {}).get(
                str(source_weapon).upper(), ()
            )
            normal_rof, _ = reviewed_weapon_cycle(effects)
            base = max(base, normal_rof)
        if buff_type == 'reload' and actual < base:
            return True
        if buff_type == 'damage' and base < 0 and actual < base:
            return True
        if buff_type != 'reload' and actual > base:
            return True
    return False


def _veteran_clone_is_registered(unit_id, clone_handled, sections):
    candidate_ids = linked_buff_variant_ids(unit_id) or {unit_id}
    clone_ids = {
        str(clone_handled.get(candidate, {}).get('clone_id') or '').upper()
        for candidate in candidate_ids
    } - {''}
    if not clone_ids:
        return False
    category = BUFF_TARGETS.get(unit_id, {}).get('category')
    field = {
        'infantry': 'veteraninfantry',
        'units': 'veteranunits',
        'aircraft': 'veteranaircraft',
        'defenses': 'veteranbuildings',
    }.get(category)
    if not field:
        return False
    for values in sections.values():
        raw = _lower_values(values).get(field)
        if raw is None:
            continue
        entries = {
            item.strip().upper()
            for item in str(raw).split(',')
            if item.strip()
        }
        if clone_ids.intersection(entries):
            return True
    return False


def validate_generated_unit_buff_changes(
    lines,
    rewards,
    clone_handled,
    *,
    require_unlocked_access=True,
    additional_unlocked_tech_ids=(),
    share_basic_equivalent_buffs=False,
    unit_specific_mode=False,
    global_production_unit_ids=(),
    excluded_unit_ids=(),
):
    """Compare active requested stacks with final clone/weapon INI sections."""
    sections = all_section_value_maps(lines)
    counts_by_unit = _active_direct_buff_counts(
        rewards,
        require_unlocked_access=require_unlocked_access,
        additional_unlocked_tech_ids=additional_unlocked_tech_ids,
        share_basic_equivalent_buffs=share_basic_equivalent_buffs,
        unit_specific_mode=unit_specific_mode,
        global_production_unit_ids=global_production_unit_ids,
    )
    excluded = {
        str(unit_id).upper() for unit_id in excluded_unit_ids
    }
    for unit_id in excluded:
        counts_by_unit.pop(unit_id, None)

    registered_weapon_ids = {
        str(value).upper()
        for section_name, values in sections.items()
        if str(section_name).casefold() == 'weapontypes'
        for value in values.values()
    }
    registered_warhead_ids = {
        str(value).upper()
        for section_name, values in sections.items()
        if str(section_name).casefold() == 'warheads'
        for value in values.values()
    }

    applied = []
    skipped = []
    for unit_id, counts in sorted(counts_by_unit.items()):
        target = BUFF_TARGETS.get(unit_id, {})
        peers = linked_buff_variant_ids(unit_id) or {unit_id}
        for buff_type, count in sorted(counts.items()):
            if buff_type in ON_KILL_BUFF_TYPES:
                # A root with no supported weapon can still use the reward
                # after deploying or switching to its linked firing form.
                candidates = peers if not target.get('linked_buff_source') else (unit_id,)
                valid = any(
                    buff_type in details.get('clone_weapon_buff_types', ())
                    and on_kill_weapon_is_effective(sections, details)
                    for peer_id in candidates
                    if (details := clone_handled.get(peer_id))
                )
            elif (
                buff_type in _WEAPON_BUFF_FIELDS
                or buff_type in SPECIAL_WEAPON_EFFECT_BUFF_TYPES
            ):
                valid = False
                for peer_id in peers:
                    details = clone_handled.get(peer_id, {})
                    if buff_type in SPECIAL_WEAPON_EFFECT_BUFF_TYPES:
                        for source_weapon, clone_weapon in (
                            details.get('weapon_clone_ids', {}) or {}
                        ).items():
                            source_weapon = str(source_weapon).upper()
                            effect_types = (
                                details.get('weapon_effects_by_id', {}) or {}
                            ).get(source_weapon, ())
                            source_warhead = (
                                details.get('weapon_source_warheads', {}) or {}
                            ).get(source_weapon, '')
                            clone_weapon_values = sections.get(
                                str(clone_weapon), {}
                            )
                            clone_warhead = str(
                                _lower_values(clone_weapon_values).get(
                                    'warhead', ''
                                ) or ''
                            ).strip()
                            if reviewed_weapon_effect_is_effective(
                                buff_type,
                                clone_weapon_values,
                                sections.get(clone_warhead, {}),
                                effect_types,
                                source_warhead,
                                clone_weapon,
                                registered_weapon_ids,
                                registered_warhead_ids,
                            ):
                                valid = True
                                break
                        if valid:
                            break
                        continue
                    timing_applied = False
                    if buff_type == 'reload':
                        timings = unit_reload_timing_values(
                            details.get('clone_base_values', {}),
                            BUFF_TARGETS.get(peer_id, target), count,
                        )
                        if timings:
                            final_values = _lower_values(sections.get(
                                str(details.get('clone_id') or ''), {},
                            ))
                            if any(
                                _numeric(final_values.get(key.lower())) != float(value)
                                for key, value in timings.items()
                            ):
                                continue
                            timing_applied = True
                    if buff_type not in set(
                        details.get('clone_weapon_buff_types', ())
                    ):
                        if timing_applied:
                            valid = True
                            break
                        continue
                    if _weapon_field_is_effective(
                        buff_type,
                        peer_id,
                        details,
                        sections,
                    ):
                        valid = True
                        break
            elif buff_type in PROTECTION_BUFF_TYPES:
                candidates = (
                    (unit_id,) if buff_type in target.get('eligible_protection_buffs', ()) else peers
                )
                valid = any(
                    buff_type in details.get('clone_unit_buff_types', ())
                    and _unit_fields_are_effective(
                        buff_type,
                        sections.get(str(details.get('clone_id') or ''), {}),
                        BUFF_TARGETS[peer_id],
                        details.get('clone_base_values', {}),
                    )
                    for peer_id in candidates
                    if (details := clone_handled.get(peer_id))
                )
            else:
                details = clone_handled.get(unit_id, {})
                clone_id = str(details.get('clone_id') or '')
                valid = bool(
                    clone_id
                    and buff_type in set(
                        details.get('clone_unit_buff_types', ())
                    )
                    and _unit_fields_are_effective(
                        buff_type,
                        sections.get(clone_id, {}),
                        target,
                        details.get('clone_base_values', {}),
                        allow_existing=bool(target.get('linked_buff_source')),
                    )
                )
            entry = {
                'unit': unit_id,
                'buff_type': buff_type,
                'stacks': int(count),
            }
            if valid:
                applied.append(entry)
            else:
                entry['reason'] = (
                    'no effective private weapon or ammo recharge change'
                    if buff_type == 'reload'
                    else 'no changed private weapon field'
                    if buff_type in (_WEAPON_BUFF_FIELDS.keys() | ON_KILL_BUFF_TYPES)
                    else 'no changed player-clone field'
                )
                skipped.append(entry)

    active = buffs_with_unlocked_access(
        rewards,
        require_unlocked_access=require_unlocked_access,
        additional_unlocked_tech_ids=additional_unlocked_tech_ids,
        share_basic_equivalent_buffs=share_basic_equivalent_buffs,
    )
    veteran_counts = {}
    for reward in canonical_rewards(active):
        if reward.get('kind') != 'buff' or reward.get('buff_type') != 'veteran':
            continue
        unit_id = str(reward.get('unit') or '').upper()
        veteran_counts[unit_id] = veteran_counts.get(unit_id, 0) + 1
        veteran_counts[unit_id] = effective_buff_count(
            reward,
            veteran_counts[unit_id],
        )
    for unit_id, count in sorted(veteran_counts.items()):
        entry = {'unit': unit_id, 'buff_type': 'veteran', 'stacks': count}
        if _veteran_clone_is_registered(unit_id, clone_handled, sections):
            applied.append(entry)
        else:
            entry['reason'] = 'player clone absent from VeteranTypes list'
            skipped.append(entry)

    return {
        'requested_effects': len(applied) + len(skipped),
        'requested_stacks': sum(
            entry['stacks'] for entry in applied + skipped
        ),
        'applied_effects': len(applied),
        'applied_stacks': sum(entry['stacks'] for entry in applied),
        'applied': applied,
        'skipped': skipped,
    }
