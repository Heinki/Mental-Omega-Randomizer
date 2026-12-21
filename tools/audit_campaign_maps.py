"""Generate and validate every installed Mental Omega campaign map.

This maintainer audit enables Yuri Prime, every configured Shop mission boon,
the composed Shop combat/economy modifiers, and maximum Tier 1 AI reward
stacks. It exercises those paths across the full campaign without starting Tk
or the game. Enemy Powerhouses is enabled to audit private reinforcement
TaskForces against each authored campaign map.
"""

from copy import deepcopy
from collections import Counter
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from randomizer.application.launch_controller import LaunchController
from randomizer.application.advanced_settings import AdvancedSettingsController
from randomizer.config.player import DEFAULT_CONFIG
from randomizer.core.paths import BATTLE_CLIENT_INI, GENERATED_MAP_DIR
from randomizer.maps._shared import (
    all_section_value_maps_preserve,
    section_value_map_preserve,
)
from randomizer.maps.base import is_generated_hooked_map
from randomizer.maps.rules import resolved_map_section_rules
from randomizer.maps.ini import parse_action_groups
from randomizer.missions.access import CONYARD_BY_MCV
from randomizer.missions.catalogue import parse_missions
from randomizer.missions.overrides import (
    MISSION_MAP_SECTION_RULES,
    MISSION_ORIGINAL_MCV_ACCESS_IDS,
)
from randomizer.rewards.catalogue import (
    MCV_UNIT_IDS,
    REWARD_POOL,
    canonical_reward,
)
from randomizer.rewards.enemy_scaling import ENEMY_BUFF_DEFINITIONS
from randomizer.rewards.rules import unlocked_reward_tech_ids
from randomizer.rewards.definitions import linked_buff_variant_ids
from randomizer.shop.mission_modifiers import MISSION_MODIFIERS
from randomizer.ui.cameos import installed_rules_registry


class _Value:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value




class _AuditLauncher(LaunchController):
    def __init__(
        self,
        reward_mode='Chaos',
        progression_mode='Shop Mode',
        enemy_effect_ids=None,
        powerhouse_stage=8,
        difficulty='Mental',
        seed='ALL-MAP-AUDIT',
    ):
        self._reward_mode = reward_mode
        self._progression_mode = progression_mode
        self.config = deepcopy(DEFAULT_CONFIG)
        self.config['generation']['reward_mode'] = reward_mode
        self.state = {}
        self.powerhouse_stage = powerhouse_stage
        self.audit_seed = seed
        self.difficulty_var = _Value(difficulty)
        self.player_color_var = _Value('Default')
        self.rainbowizer_var = _Value(False)
        self.eva_voice_var = _Value('Mission default')
        self.logs = []
        self.enemy_applications = {}
        reward_by_name = {
            reward.get('name'): reward for reward in REWARD_POOL
            if reward.get('name')
        }
        player_reward_ids = [
            'Epsilon Elite Access',
            'GI Access',
            'GI Firepower I',
            'GI Armor Plating I',
            'Gear Change Power',
            'Hunter-Seeker Power',
            'Soviet Repair Crane Access',
            'Industrial Plant Access',
            'Allied MCV Access',
            'Soviet MCV Access',
            'Epsilon MCV Access',
            'Foehn MCV Access',
            'Rhino Heavy Tank Access',
            "Stalin's Fist Access",
            "Stalin's Fist Drill I",
            "Stalin's Fist Logistics I",
            "Stalin's Fist Mobility I",
            "Stalin's Fist Armor Plating I",
            "Stalin's Fist Reinforced Frames I",
            "Stalin's Fist Recon Package I",
            "Stalin's Fist Stealth Systems I",
            "Stalin's Fist Sensor Suite I",
            'Allied Engineer Stealth Systems I',
            'Soviet Engineer Stealth Systems I',
            'Epsilon Engineer Stealth Systems I',
            'Foehn Engineer Stealth Systems I',
            'Stinger Access',
            'Tanya Access',
        ]
        for modifier in MISSION_MODIFIERS:
            player_reward_ids.extend(modifier.player_reward_ids)
        self.player_rewards = [
            canonical_reward(reward_by_name[reward_id])
            for reward_id in player_reward_ids
        ]
        self.enemy_entries = []
        selected_enemy_effect_ids = (
            None
            if enemy_effect_ids is None
            else {str(effect_id) for effect_id in enemy_effect_ids}
        )
        for definition in ENEMY_BUFF_DEFINITIONS:
            if (
                selected_enemy_effect_ids is None
                and not str(definition['id']).startswith('tier1_')
                and definition['id'] != 'powerhouse'
            ) or (
                selected_enemy_effect_ids is not None
                and definition['id'] not in selected_enemy_effect_ids
            ):
                continue
            reward = canonical_reward({'name': definition['name']})
            for _stack in range(int(definition['maximum_stacks'])):
                self.enemy_entries.append({
                    'reward': reward,
                    'source': 'all-map audit',
                    'earned_from': 'maximum configured stack audit',
                })

    def append_log(self, message, error=False):
        self.logs.append((bool(error), str(message)))

    def randomizer_launch_active(self):
        return True

    def randomize_unit_access_enabled(self):
        return True

    def active_launch_campaign_filter(self):
        return 'All Campaigns'

    def active_reward_mode(self):
        return self._reward_mode

    def active_progression_mode(self):
        return self._progression_mode

    def shop_launch_active(self):
        return self._progression_mode == 'Shop Mode'

    def active_reward_settings(self):
        settings = dict(self.config['generation'])
        settings.update({
            'shop_stage': self.powerhouse_stage,
            'shop_player_damage_percent': 1.25,
            'shop_player_armor_percent': 0.8,
            'shop_production_time_percent': 0.75,
            'shop_combat_production_time_percent': 1.2,
            'shop_player_cost_percent': 1.2,
            'shop_mission_starting_credits_flat': -3000,
        })
        return settings

    def active_launch_seed(self):
        return self.audit_seed

    def active_launch_rewards(self):
        return list(self.player_rewards)

    def launch_rewards_for_mission(self, _code):
        return list(self.player_rewards)

    def mission_effective_unlocked_tech_ids(
        self, _mission, _lines, additional_tech_ids=()
    ):
        return set(unlocked_reward_tech_ids(self.player_rewards)).union(
            str(unit_id).upper() for unit_id in additional_tech_ids
        )

    def active_enemy_scaling_entries(self):
        return list(self.enemy_entries)

    def mission_failure_stack(self, _code):
        return 0

    def failure_assistance_enabled(self):
        return False

    def share_chaos_role_buffs_enabled(self):
        return False

    def mission_checks(self, _code):
        return []

    def cache_mission_assistance_units(self, _code, _unit_ids):
        return None

    def record_enemy_reward_applications(self, code, applications):
        self.enemy_applications[code] = deepcopy(applications)

    def active_starting_rewards_for_report(self):
        return []

    def active_progression_rewards_for_report(self):
        return list(self.player_rewards)

    def active_starting_tier_one_expanded_ids(self):
        return ()

    def active_starting_tier_one_defense_expanded_ids(self):
        return ()

    def active_starting_tier_one_unit_ids(self):
        return ()

    def active_starting_tier_one_defense_ids(self):
        return ()

    def active_standard_starter_families(self):
        return ()

    def active_unlocked_reward_tech_ids(self):
        return unlocked_reward_tech_ids(self.player_rewards)

    def launch_state_document(self):
        return {
            'seed': 'ALL-MAP-AUDIT',
            'campaign_filter': 'All Campaigns',
            'progression_mode': self._progression_mode,
            'earned_rewards': self.player_rewards,
        }


def _assert_mermaid_tanya(path, context):
    mermaid_lines = path.read_text(
        encoding='utf-8', errors='ignore'
    ).splitlines()
    tanya = section_value_map_preserve(mermaid_lines, 'TANY')
    forbidden = next(
        (
            str(value).upper()
            for key, value in tanya.items()
            if str(key).lower() == 'factoryowners.forbidden'
        ),
        '',
    )
    if 'MORPLAYER' in forbidden.split(','):
        raise AssertionError(
            f'ASIREN native TANY received the player production gate in {context}'
        )




def _assert_miner_docking(path):
    """Audit actual generated native/clone refinery compatibility."""
    _superweapons, installed = installed_rules_registry(synchronous=True)
    generated = all_section_value_maps_preserve(path.read_text().splitlines())
    effective = {
        name.upper(): {key.lower(): str(value) for key, value in values.items()}
        for name, values in installed.items()
    }
    for name, values in generated.items():
        effective.setdefault(name.upper(), {}).update({
            key.lower(): str(value) for key, value in values.items()
        })

    def registered(list_name):
        return {
            str(value).strip().upper()
            for registry in (installed, generated)
            for name, values in registry.items()
            if name.lower() == list_name.lower()
            for value in values.values()
        }

    refineries = {
        name for name in registered('BuildingTypes')
        if effective.get(name, {}).get('refinery', '').lower() == 'yes'
    }
    vehicles = registered('VehicleTypes')
    miners = {
        name for name in vehicles
        if effective.get(name, {}).get('harvester', '').lower() == 'yes'
    }
    assert miners and refineries, path.name
    for miner in miners:
        docks = {
            dock.strip().upper()
            for dock in effective[miner].get('dock', '').split(',')
        }
        assert refineries <= docks, (path.name, miner, sorted(refineries - docks))
        unloading = effective[miner].get('unloadingclass', '').strip().upper()
        if unloading and unloading not in {'NONE', '<NONE>'}:
            assert unloading in vehicles and unloading in effective, (path.name, miner, unloading)


def _assert_targeted_contracts(generated_paths):
    installed_superweapons, _installed_sections = installed_rules_registry(
        synchronous=True
    )
    independent_prototypes = (
        'JACKAL', 'JACKALP',
        'DIVER', 'DIVERP',
        'TARCHIA', 'TARCHIAP',
    )
    for unit_id in independent_prototypes:
        linked_ids = linked_buff_variant_ids(unit_id)
        if linked_ids != frozenset({unit_id}):
            raise AssertionError(
                f'{unit_id} incorrectly shares direct buffs with {sorted(linked_ids)}'
            )
    advanced_ids = {
        entry['id']
        for entry in AdvancedSettingsController.advanced_unit_pool_entries(
            object()
        )
    }
    missing_prototypes = set(independent_prototypes) - advanced_ids
    if missing_prototypes:
        raise AssertionError(
            'Advanced access pool omitted independent units: '
            + ', '.join(sorted(missing_prototypes))
        )

    mermaid = next(
        path for path in generated_paths if path.name.upper() == 'ASIREN.MAP'
    )
    _assert_mermaid_tanya(mermaid, 'Shop Mode/Chaos')

    rele = next(
        path for path in generated_paths if path.name.upper() == 'ARELE.MAP'
    )
    rele_lines = rele.read_text(
        encoding='utf-8', errors='ignore'
    ).splitlines()
    rele_weapons = {
        str(value).upper()
        for value in section_value_map_preserve(
            rele_lines, 'WeaponTypes'
        ).values()
    }
    orphaned_rele_weapons = {
        'CRUISERCANNONA2', 'CRUISERCANNONBE2'
    } & rele_weapons
    if orphaned_rele_weapons:
        raise AssertionError(
            'ARELE retains undefined WeaponTypes: '
            + ', '.join(sorted(orphaned_rele_weapons))
        )

    scrapyard = next(
        path for path in generated_paths if path.name.upper() == 'ESCRAP.MAP'
    )
    scrapyard_lines = scrapyard.read_text(
        encoding='utf-8', errors='ignore'
    ).splitlines()
    scrapyard_events = section_value_map_preserve(scrapyard_lines, 'Events')
    stinger_loss = str(scrapyard_events.get('01000028', '')).split(',')
    if len(stinger_loss) < 5 or stinger_loss[4].upper() != 'STING':
        raise AssertionError(
            'ESCRAP Event 01000028 no longer watches native story STING'
        )
    stalins_fist_loss = str(
        scrapyard_events.get('01000032', '')
    ).split(',')
    if (
        len(stalins_fist_loss) < 9
        or stalins_fist_loss[4].upper() != 'MWF'
        or stalins_fist_loss[8].upper() != 'NAFIST'
    ):
        raise AssertionError(
            'ESCRAP Event 01000032 no longer watches native story '
            'MWF/NAFIST'
        )
    scrapyard_units = section_value_map_preserve(scrapyard_lines, 'Units')
    if not any(
        len(tokens) >= 2
        and tokens[0].lower() == 'scorpioncell house'
        and tokens[1].upper() == 'MWF'
        for value in scrapyard_units.values()
        if (tokens := [token.strip() for token in str(value).split(',')])
    ):
        raise AssertionError(
            'ESCRAP starting Stalin\'s Fist no longer uses native MWF'
        )
    stalins_fist_taskforce = section_value_map_preserve(
        scrapyard_lines, '01000321'
    )
    if not any(
        len(tokens) >= 2 and tokens[1].upper() == 'MWF'
        for value in stalins_fist_taskforce.values()
        if (tokens := [token.strip() for token in str(value).split(',')])
    ):
        raise AssertionError(
            'ESCRAP scripted Stalin\'s Fist no longer uses native MWF'
        )
    player_stalins_fist = section_value_map_preserve(
        scrapyard_lines, 'MORPMWF'
    )
    if (
        player_stalins_fist.get('Speed') != '6'
        or str(player_stalins_fist.get('Cloakable')).lower() != 'yes'
        or str(player_stalins_fist.get('Sensors')).lower() != 'yes'
    ):
        raise AssertionError(
            'ESCRAP isolated player Stalin\'s Fist lost its earned buffs'
        )

    shipwrecked = next(
        path for path in generated_paths if path.name.upper() == 'ESHIP.MAP'
    )
    ship_lines = shipwrecked.read_text(
        encoding='utf-8', errors='ignore'
    ).splitlines()
    humvee = section_value_map_preserve(ship_lines, 'AHMV')
    if any(
        str(value).upper().startswith('MORE1AHMV')
        for key, value in humvee.items()
        if str(key).lower() in {'primary', 'eliteprimary'}
    ):
        raise AssertionError('ESHIP hostile AHMV received a tier weapon clone')


    for mission_code in ('ESHIP', 'SHBD', 'SEXIST'):
        path = next(
            candidate for candidate in generated_paths
            if candidate.name.upper() == f'{mission_code}.MAP'
        )
        lines = path.read_text(
            encoding='utf-8', errors='ignore'
        ).splitlines()
        industrial_plant_ids = [
            str(type_id)
            for type_id in section_value_map_preserve(
                lines, 'BuildingTypes'
            ).values()
            if str(type_id).upper().startswith('MORPNAINDP')
        ]
        if len(industrial_plant_ids) != 1:
            raise AssertionError(
                f'{mission_code} has no unique registered Industrial Plant clone'
            )
        industrial_plant = section_value_map_preserve(
            lines, industrial_plant_ids[0]
        )
        gear_change = section_value_map_preserve(lines, 'MORGearChange')
        gear_spawner = section_value_map_preserve(lines, 'MORGearSpawner')
        gear_warhead = section_value_map_preserve(lines, 'MORGearWH')
        if any(
            industrial_plant.get(key)
            for key in ('SuperWeapon', 'SuperWeapon2', 'SuperWeapons')
        ):
            raise AssertionError(
                f'{mission_code} Industrial Plant still grants Gear Change'
            )
        if (
            gear_change.get('HunterSeeker.Type') != 'MORGearSpawner'
            or gear_change.get('HunterSeeker.Buildings') != 'MORGearProvider'
            or gear_change.get('SW.AuxBuildings')
        ):
            raise AssertionError(
                f'{mission_code} private Gear Change lacks portable providers'
            )
        required_factions = {'UnitedStates', 'USSR', 'PsiCorps', 'Guild1'}
        if not required_factions.issubset(
            str(gear_spawner.get('Owner') or '').split(',')
        ):
            raise AssertionError(
                f'{mission_code} Gear Change spawner rejects a faction'
            )
        if (
            gear_warhead.get('Versus.fact') != '3%'
            or str(gear_warhead.get('AffectsOwner')).lower() != 'yes'
        ):
            raise AssertionError(
                f'{mission_code} Gear Change no longer disables owned War Factories'
            )
        runtime_superweapons = []
        seen_superweapons = set()
        for power_id in (
            *installed_superweapons,
            *section_value_map_preserve(lines, 'SuperWeaponTypes').values(),
        ):
            normalized = str(power_id).lower()
            if normalized not in seen_superweapons:
                seen_superweapons.add(normalized)
                runtime_superweapons.append(str(power_id))
        gear_index = next(
            (
                index for index, power_id in enumerate(runtime_superweapons)
                if power_id.lower() == 'morgearchange'
            ),
            None,
        )
        gear_granted = any(
            group[0] == '34' and group[2] == str(gear_index)
            for action in section_value_map_preserve(lines, 'Actions').values()
            for _count, groups in (parse_action_groups(action),)
            for group in groups
        )
        if gear_index is None or not gear_granted:
            raise AssertionError(
                f'{mission_code} Gear Change lacks an action-34 grant'
            )
        if mission_code in {'SHBD', 'SEXIST'} and 'MORPNAFIST' not in (
            _mission_prerequisites(
                section_value_map_preserve(lines, 'MORPHTNK')
            )
        ):
            raise AssertionError(
                f'{mission_code} Rhino lacks deployed Stalin\'s Fist factory path'
            )

    for mission_code in ('EACCEL', 'AREDDAWN', 'SHBD'):
        path = next(
            candidate for candidate in generated_paths
            if candidate.name.upper() == f'{mission_code}.MAP'
        )
        lines = path.read_text(
            encoding='utf-8', errors='ignore'
        ).splitlines()
        airborne = section_value_map_preserve(lines, 'MORAmericanParaDrop')
        payload_ids = [
            type_id.strip()
            for type_id in str(airborne.get('ParaDrop.Types') or '').split(',')
            if type_id.strip()
        ]
        guardian_ids = [
            type_id for type_id in payload_ids
            if section_value_map_preserve(lines, type_id).get('Image') == 'GGI2'
        ]
        if len(guardian_ids) != 1:
            raise AssertionError(
                f'{mission_code} Airborne lacks one Guardian GI player clone'
            )
        guardian_id = guardian_ids[0]
        guardian = section_value_map_preserve(lines, guardian_id)
        if (
            str(guardian.get('Selectable') or '').lower() == 'no'
            or str(guardian.get('IsSelectableCombatant') or '').lower() != 'yes'
        ):
            raise AssertionError(
                f'{mission_code} Airborne Guardian GI is uncontrollable'
            )
        if mission_code == 'AREDDAWN' and not any(
            len(tokens) >= 2
            and tokens[0].lower() == 'unitedstates house'
            and tokens[1].upper() == guardian_id.upper()
            for value in section_value_map_preserve(lines, 'Infantry').values()
            if (tokens := [token.strip() for token in str(value).split(',')])
        ):
            raise AssertionError(
                'AREDDAWN starting Guardian GIs do not use the selectable clone'
            )

    yuri_prime_maps = 0
    for path in generated_paths:
        lines = path.read_text(encoding='utf-8', errors='ignore').splitlines()
        values = section_value_map_preserve(lines, 'MORPYURIPR')
        if not values:
            continue
        yuri_prime_maps += 1
        cloneable = next(
            (
                value for key, value in values.items()
                if str(key).lower() == 'cloneable'
            ),
            '',
        )
        if str(cloneable).lower() == 'no':
            raise AssertionError(f'{path.name} blocks cloning MORPYURIPR')
    if not yuri_prime_maps:
        raise AssertionError('No generated map contained MORPYURIPR')

    for path in generated_paths:
        lines = path.read_text(encoding='utf-8', errors='ignore').splitlines()
        sections = all_section_value_maps_preserve(lines)
        sections_by_lower = {
            str(section).lower(): values
            for section, values in sections.items()
        }
        enemy_weapon_ids = [
            str(value)
            for value in sections_by_lower.get('weapontypes', {}).values()
            if str(value).upper().startswith('MORE')
        ]
        for weapon_id in enemy_weapon_ids:
            values = sections_by_lower.get(weapon_id.lower(), {})
            missing = [
                key for key in ('Projectile', 'Warhead') if key not in values
            ]
            if missing:
                raise AssertionError(
                    f'{path.name} enemy weapon {weapon_id} lacks exact-cased '
                    f'{", ".join(missing)}'
                )


def _assert_mermaid_mode_matrix(missions):
    mermaid = next(mission for mission in missions if mission['code'] == 'ASIREN')
    for progression_mode in ('Mission List', 'Grid Mode', 'Shop Mode'):
        for reward_mode in ('Standard', 'Chaos'):
            launcher = _AuditLauncher(
                reward_mode=reward_mode,
                progression_mode=progression_mode,
            )
            allowed = unlocked_reward_tech_ids(launcher.player_rewards)
            extra_rules = launcher.map_rules_for_launch(
                allowed_unlocked_tech_ids=allowed
            )
            hook = launcher.prepare_hooked_map(mermaid, extra_rules=extra_rules)
            if hook is None:
                raise AssertionError(
                    f'No ASIREN map for {progression_mode}/{reward_mode}'
                )
            generated_path = GENERATED_MAP_DIR / mermaid['scenario'].upper()
            _assert_mermaid_tanya(
                generated_path,
                f'{progression_mode}/{reward_mode}',
            )
            root_map = Path(hook['root_map'])
            if root_map.is_file() and is_generated_hooked_map(root_map):
                root_map.unlink()


def _assert_reported_mission_mode_matrix(missions):
    """Check Remnant, Parasomnia, and Gridlock with full AI rewards."""
    for progression_mode in ('Mission List', 'Grid Mode', 'Shop Mode'):
        for reward_mode in ('Standard', 'Chaos'):
            launcher = _AuditLauncher(
                reward_mode=reward_mode,
                progression_mode=progression_mode,
                enemy_effect_ids=[item['id'] for item in ENEMY_BUFF_DEFINITIONS],
            )
            for code in ('FREMNANT', 'ASOMNIA', 'AGRID'):
                mission = next(item for item in missions if item['code'] == code)
                context = f'{code}/{progression_mode}/{reward_mode}'
                source = all_section_value_maps_preserve(
                    launcher.extract_campaign_map(mission['scenario'])
                    .read_text(encoding='utf-8-sig').splitlines()
                )
                rules = launcher.map_rules_for_launch(
                    allowed_unlocked_tech_ids=unlocked_reward_tech_ids(
                        launcher.player_rewards
                    )
                )
                for section, values in launcher.mission_required_launch_rules(
                    mission
                ).items():
                    rules.setdefault(section, {}).update(values)
                hook = launcher.prepare_hooked_map(mission, extra_rules=rules)
                if hook is None:
                    raise AssertionError(f'No generated map for {context}')
                path = GENERATED_MAP_DIR / mission['scenario'].upper()
                sections = all_section_value_maps_preserve(
                    path.read_text(encoding='utf-8-sig').splitlines()
                )
                if code == 'ASOMNIA':
                    if launcher.enemy_applications.get(code) != []:
                        raise AssertionError(f'AI scaling broke opening safety: {context}')
                    if not any(
                        f'Skipped all configured AI scaling rewards for {code}:' in msg
                        for _error, msg in launcher.logs
                    ):
                        raise AssertionError(f'Missing opening-safety log: {context}')
                elif code == 'AGRID':
                    nuke = sections.get('MORENuke', {})
                    if (
                        nuke.get('RechargeTime') != '10'
                        or nuke.get('SW.InitialReady') != 'no'
                        or sections['NukeSpecial']['RechargeTime'] != '0.03'
                        or sections['NukeSpecial'].get('SW.AllowAI')
                        != source['NukeSpecial'].get('SW.AllowAI')
                    ):
                        raise AssertionError(f'AI nuke cooldown isolation failed: {context}')
                    for section in ('Triggers', 'Actions', 'Events'):
                        if sections[section]['01000757'] != source[section]['01000757']:
                            raise AssertionError(f'Scripted nuclear salvo changed: {context}')
                else:
                    action_id = '01000302'
                    if sections['Actions'][action_id] != source['Actions'][action_id]:
                        raise AssertionError(f'MCV announcement/unlock changed: {context}')
                    _, actions = parse_action_groups(sections['Actions'][action_id])
                    unlocks = {group[2]: int(group[7]) for group in actions if group[0] == '106'}
                    player_level = int(sections['Guild3 House']['TechLevel'])
                    registered = set(sections.get('VehicleTypes', {}).values())
                    for unit_id in ('AMCV', 'SMCV'):
                        values = sections[unit_id]
                        if not int(values['TechLevel']) > player_level >= unlocks[unit_id]:
                            raise AssertionError(f'{unit_id} lost delayed unlock: {context}')
                        for field in ('ForbiddenHouses', 'FactoryOwners.Forbidden'):
                            denied = set(str(values.get(field, '')).lower().split(','))
                            if denied.intersection({'guild3', 'morplayer'}):
                                raise AssertionError(f'{unit_id} player production forbidden: {context}')
                        # Standard can prepare a locked reference counterpart
                        # through the Construction Yard's linked buff family.
                        # Only the native MCV may become buildable at unlock.
                        clone_id = 'MORP' + unit_id
                        if clone_id in registered:
                            clone_level = int(sections[clone_id]['TechLevel'])
                            if 0 <= clone_level <= player_level:
                                raise AssertionError(f'{unit_id} duplicate MCV production: {context}')
                            for value in sections.get('Actions', {}).values():
                                _, groups = parse_action_groups(value)
                                if any(group[0] == '106' and group[2] == clone_id
                                       for group in groups):
                                    raise AssertionError(f'{unit_id} clone unlocked by script: {context}')
                        for field in ('Owner', 'RequiredHouses'):
                            if 'Guild3' not in values[field].split(','):
                                raise AssertionError(f'{unit_id} missing player access: {context}')
                        if any('MOR' in str(value) for key, value in values.items()
                               if key.startswith('Prerequisite')):
                            raise AssertionError(f'{unit_id} retains generated prerequisite gate: {context}')
                root_map = Path(hook['root_map'])
                if root_map.is_file() and is_generated_hooked_map(root_map):
                    root_map.unlink()


def _assert_enemy_power_cooldowns(missions):
    """Audit real campaign AI grants against authored script-only cooldowns."""
    installed_types, installed = installed_rules_registry(synchronous=True)
    offensive_ids = {
        definition['id'] for definition in ENEMY_BUFF_DEFINITIONS
        if definition.get('use_existing_power')
    }
    isolated = []
    for mission in missions:
        launcher = _AuditLauncher(enemy_effect_ids=offensive_ids)
        source = all_section_value_maps_preserve(
            launcher.extract_campaign_map(mission['scenario'])
            .read_text(encoding='utf-8-sig').splitlines()
        )
        rules = launcher.map_rules_for_launch(
            allowed_unlocked_tech_ids=unlocked_reward_tech_ids(launcher.player_rewards)
        )
        for section, values in launcher.mission_required_launch_rules(mission).items():
            rules.setdefault(section, {}).update(values)
        hook = launcher.prepare_hooked_map(mission, extra_rules=rules)
        if hook is None:
            raise AssertionError(f'No AI cooldown audit map for {mission["code"]}')
        try:
            lines = (GENERATED_MAP_DIR / mission['scenario'].upper()).read_text(
                encoding='utf-8-sig'
            ).splitlines()
            sections = all_section_value_maps_preserve(lines)
            runtime_types = list(dict.fromkeys([
                *installed_types, *sections.get('SuperWeaponTypes', {}).values(),
            ]))
            grants = [
                group[2]
                for trigger_id, value in sections.get('Triggers', {}).items()
                if 'MOR Earned Superweapons' in value
                for group in parse_action_groups(sections['Actions'][trigger_id])[1]
                if group[0] == '34'
            ]
            applications = launcher.enemy_applications.get(mission['code'], ())
            for definition in ENEMY_BUFF_DEFINITIONS:
                if definition['id'] not in offensive_ids:
                    continue
                power_id = definition['superweapon']
                native = source.get(power_id, {})
                cooldown = float(installed[power_id]['RechargeTime'])
                if float(native.get('RechargeTime', cooldown)) >= cooldown:
                    continue
                generated_native = sections.get(power_id, {})
                if (
                    any(generated_native.get(key) != value
                        for key, value in native.items())
                    or any(generated_native.get(key) != native.get(key)
                           for key in ('SW.AllowAI', 'SW.AITargeting',
                                       'SW.AITargeting.Constraints'))
                ):
                    raise AssertionError(
                        f'{mission["code"]}: scripted {power_id} rules changed'
                    )
                native_index = str(runtime_types.index(power_id))
                if native_index in grants:
                    raise AssertionError(
                        f'{mission["code"]}: AI reward grants rapid native {power_id}'
                    )
                if not any(entry.get('effect_id') == definition['id']
                           for entry in applications):
                    continue
                clone_prefix = canonical_reward({
                    'name': definition['name'],
                })['enemy_superweapon_clone']
                clones = [
                    (index, sections.get(type_id, {}))
                    for index, type_id in enumerate(runtime_types)
                    if type_id.startswith(clone_prefix)
                ]
                if len(clones) != 1:
                    raise AssertionError(f'{mission["code"]}: missing isolated {power_id}')
                index, clone = clones[0]
                if (
                    float(clone['RechargeTime']) != cooldown
                    or clone.get('SW.InitialReady') != 'no'
                    or clone.get('SW.UseAITargeting') != 'yes'
                    or clone.get('SW.AllowPlayer') != 'no'
                    or clone.get('SW.AllowAI') != 'yes'
                    or any(clone.get(field) != installed[power_id].get(field)
                           for field in ('Type', 'Action', 'WeaponType', 'Nuke.Payload'))
                    or grants.count(str(index)) != 1
                ):
                    raise AssertionError(f'{mission["code"]}: unsafe isolated {power_id}')
                isolated.append((mission['code'], power_id, cooldown))
        finally:
            root_map = Path(hook['root_map'])
            if root_map.is_file() and is_generated_hooked_map(root_map):
                root_map.unlink()
    if ('AGRID', 'NukeSpecial', 10.0) not in isolated:
        raise AssertionError('Gridlock AI nuke did not receive its normal cooldown')
    print(f'Campaign AI power cooldown audit: {isolated}', flush=True)


def _assert_engineer_boarding(source, generated, context):
    """Compare installed driver-removal triggers with registered player Engineers."""
    drivers = {
        key for key, action in source.get('Actions', {}).items()
        if any(group[0] == '147' for group in parse_action_groups(action)[1])
    }
    for key in drivers:
        if generated['Actions'].get(key) != source['Actions'][key]:
            raise AssertionError(f'{context} changed driver removal action {key}')
    removes_drivers = bool(drivers) or any(
        step.partition(',')[0].strip() == '66'
        for script in source.get('ScriptTypes', {}).values()
        for key, step in source.get(script, {}).items()
        if key.isdigit()
    )
    # Include compact Engineering Team payload IDs as well as factory clones.
    found_cloak = False
    for unit in generated.get('InfantryTypes', {}).values():
        values = generated.get(unit, {})
        if values.get('Engineer') != 'yes':
            continue
        if values.get('CanDrive') != 'yes' or values.get('VehicleThief') == 'yes':
            raise AssertionError(f'{context} changed vehicle access for {unit}')
        cloaked = values.get('Cloakable') == 'yes'
        found_cloak |= cloaked
        toggle = values.get('Cloakable.Deployed') == 'yes'
        if toggle != (removes_drivers and cloaked):
            raise AssertionError(f'{context} incorrect boarding cloak for {unit}')
        if toggle and (values.get('Deployer'), values.get('DeployFire')) != ('yes', 'yes'):
            raise AssertionError(f'{context} missing Engineer deployment for {unit}')
    if not found_cloak:
        raise AssertionError(f'{context} missing Stealth Systems Engineer')


def _assert_campaign_vehicles(source_path, generated_path, context):
    """Check Engineer boarding and deployment into unchanged native Yards."""
    source_lines = source_path.read_text(encoding='utf-8-sig').splitlines()
    source = all_section_value_maps_preserve(source_lines)
    generated = all_section_value_maps_preserve(
        generated_path.read_text(encoding='utf-8-sig').splitlines()
    )
    _assert_engineer_boarding(source, generated, context)
    # Unchanged buildings inherit installed prerequisites without a generated
    # map section. Locked rewards no longer create incidental building clones
    # that used to mask this omission in the audit.
    _powers, installed = installed_rules_registry(synchronous=True)
    effective_rules = {
        name: {**installed.get(name, {}), **generated.get(name, {})}
        for name in set(installed) | set(generated)
    }
    reviewed_overrides = resolved_map_section_rules(
        source_lines, MISSION_MAP_SECTION_RULES.get(context, {})
    )
    reviewed_native_access = set(
        MISSION_ORIGINAL_MCV_ACCESS_IDS.get(context, ())
    )
    native_conyard_ids = {
        str(conyard_id).upper()
        for conyard_id in CONYARD_BY_MCV.values()
    }
    native_chain_ids = set(MCV_UNIT_IDS) | native_conyard_ids
    registered_vehicles = set(generated.get('VehicleTypes', {}).values())
    for techno_id in sorted(native_chain_ids):
        if techno_id in reviewed_native_access:
            continue
        expected = dict(source.get(techno_id, {}))
        expected.update(reviewed_overrides.get(techno_id, {}))
        if generated.get(techno_id, {}) != expected:
            raise AssertionError(
                f'{context} changed native MCV-chain {techno_id} rules'
            )

    for unit_id in sorted(MCV_UNIT_IDS):
        if unit_id in reviewed_native_access:
            continue
        clone_id = 'MORP' + unit_id
        if clone_id not in registered_vehicles:
            continue
        clone_values = generated.get(clone_id, {})
        if clone_values.get('TechLevel') != '1':
            raise AssertionError(f'{context} locked earned MCV clone {clone_id}')
        deploy_target = str(clone_values.get('DeploysInto') or '').upper()
        expected_target = str(CONYARD_BY_MCV[unit_id]).upper()
        if deploy_target != expected_target:
            raise AssertionError(
                f'{context} MCV clone {clone_id} does not deploy into '
                f'native Yard {expected_target}'
            )
        if not any(
            deploy_target in {
                token.strip().upper()
                for key, value in values.items()
                if (
                    str(key).lower() == 'prerequisite'
                    or str(key).lower().startswith('prerequisite.list')
                )
                for token in str(value).split(',')
            }
            for values in effective_rules.values()
        ):
            raise AssertionError(
                f'{context} native Yard {deploy_target} unlocks no structures'
            )

    # Any existing map reference to a native MCV or Construction Yard is
    # story data. Preserve it in every section, not merely known trigger and
    # placement sections: an exact-ID condition can appear almost anywhere.
    for section, source_values in source.items():
        generated_values = generated.get(section, {})
        for key, value in source_values.items():
            source_tokens = str(value).split(',')
            mcv_positions = {
                index: token.strip().upper()
                for index, token in enumerate(source_tokens)
                if token.strip().upper() in native_chain_ids
            }
            if not mcv_positions:
                continue
            generated_tokens = str(generated_values.get(key, '')).split(',')
            if any(
                index >= len(generated_tokens)
                or generated_tokens[index].strip().upper() != unit_id
                for index, unit_id in mcv_positions.items()
            ):
                raise AssertionError(
                    f'{context} changed native MCV reference '
                    f'{section}/{key}'
                )


def _assert_all_mission_mcv_mode(
    missions,
    *,
    reward_mode,
    progression_mode,
):
    """Exercise MCV rewards across every mission in another rules mode."""
    launcher = _AuditLauncher(
        reward_mode=reward_mode,
        progression_mode=progression_mode,
    )
    allowed = unlocked_reward_tech_ids(launcher.player_rewards)
    extra_rules = launcher.map_rules_for_launch(
        allowed_unlocked_tech_ids=allowed
    )
    for mission in missions:
        launch_rules = deepcopy(extra_rules)
        for section, values in launcher.mission_required_launch_rules(
            mission
        ).items():
            launch_rules.setdefault(section, {}).update(values)
        hook = launcher.prepare_hooked_map(
            mission, extra_rules=launch_rules
        )
        if hook is None:
            raise AssertionError(
                f'No generated {reward_mode}/{progression_mode} map for '
                f'{mission["code"]}'
            )
        generated_path = GENERATED_MAP_DIR / mission['scenario'].upper()
        _assert_miner_docking(generated_path)
        _assert_campaign_vehicles(
            launcher.extract_campaign_map(mission['scenario']),
            generated_path,
            mission['code'],
        )
        root_map = Path(hook['root_map'])
        if root_map.is_file() and is_generated_hooked_map(root_map):
            root_map.unlink()


def _mission_prerequisites(values):
    prerequisites = [str(values.get('Prerequisite') or '').upper()]
    try:
        list_count = int(str(values.get('Prerequisite.Lists') or '0'))
    except ValueError:
        list_count = 0
    prerequisites.extend(
        str(values.get(f'Prerequisite.List{index}') or '').upper()
        for index in range(1, list_count + 1)
    )
    return {value for value in prerequisites if value}


def _assert_golden_gate_transport_factories(missions):
    mission = next(mission for mission in missions if mission['code'] == 'SGGATE')
    for reward_mode in ('Standard', 'Chaos'):
        launcher = _AuditLauncher(
            reward_mode=reward_mode,
            progression_mode='Shop Mode',
        )
        allowed = unlocked_reward_tech_ids(launcher.player_rewards)
        extra_rules = launcher.map_rules_for_launch(
            allowed_unlocked_tech_ids=allowed
        )
        for section, values in launcher.mission_required_launch_rules(
            mission
        ).items():
            extra_rules.setdefault(section, {}).update(values)
        hook = launcher.prepare_hooked_map(mission, extra_rules=extra_rules)
        if hook is None:
            raise AssertionError(f'No SGGATE map for Shop Mode/{reward_mode}')
        generated_path = GENERATED_MAP_DIR / mission['scenario'].upper()
        transport = section_value_map_preserve(
            generated_path.read_text(
                encoding='utf-8', errors='ignore'
            ).splitlines(),
            'MORPSAPC',
        )
        missing = {'GAWEAP', 'NAYARD'} - _mission_prerequisites(transport)
        if missing:
            raise AssertionError(
                f'SGGATE Shop Mode/{reward_mode} Zubr lacks factory path(s): '
                + ', '.join(sorted(missing))
            )
        root_map = Path(hook['root_map'])
        if root_map.is_file() and is_generated_hooked_map(root_map):
            root_map.unlink()


def _assert_mode_switch_buff_clones(missions, reward_mode='Chaos'):
    linked_modes = {
        'ETNK': 'ETNK2',
        'AERO': 'AERO2',
        'AHVYBOT2': 'AHVYBOT2B',
        'SUB': 'SUB2',
        'DEVO': 'DEVOD',
        'BURA': 'BURA2',
        'BASS': 'BASS2',
        'CHRTNK': 'CHRTNK2',
        'DRON': 'DRON2',
        'SIREN': 'SIREN2',
        'TRIKE': 'TRIKE2',
        'SHADOW': 'SHADOWF',
        'ROADR': 'ROADR2',
        'ARCH': 'ARCH2',
    }
    deployed_modes = {
        'SWPR': 'FASWPR',
    }
    reward_by_name = {
        reward.get('name'): reward
        for reward in REWARD_POOL
        if reward.get('name')
    }
    from randomizer.rewards.catalogue import BUFF_TARGETS
    _installed_superweapons, installed_sections = installed_rules_registry(
        synchronous=True
    )
    installed_by_upper = {
        str(section_id).upper(): values
        for section_id, values in installed_sections.items()
    }
    discovered_modes = {}
    for source_id, target in BUFF_TARGETS.items():
        if target.get('linked_buff_source'):
            continue
        installed_values = installed_by_upper.get(source_id.upper(), {})
        mode_id = next((
            str(value).strip().upper()
            for key, value in installed_values.items()
            if str(key).lower() == 'convert.deploy'
        ), '')
        if mode_id and mode_id not in {'NONE', '<NONE>'}:
            discovered_modes[source_id.upper()] = mode_id
    if discovered_modes != linked_modes:
        raise AssertionError(
            'Mode-switch audit list differs from installed reward units: '
            f'configured={linked_modes}, installed={discovered_modes}'
        )
    reward_names = []
    for source_id in (*linked_modes, *deployed_modes):
        label = BUFF_TARGETS[source_id]['label']
        reward_names.append(f'{label} Access')
        for suffix in ('Firepower I', 'Weapon Tuning I', 'Optics I'):
            reward_name = f'{label} {suffix}'
            if reward_name in reward_by_name:
                reward_names.append(reward_name)
    launcher = _AuditLauncher(reward_mode=reward_mode)
    launcher.player_rewards = [
        canonical_reward(reward_by_name[name]) for name in reward_names
    ]
    allowed = unlocked_reward_tech_ids(launcher.player_rewards)
    extra_rules = launcher.map_rules_for_launch(
        allowed_unlocked_tech_ids=allowed
    )
    mission = next(mission for mission in missions if mission['code'] == 'SHBD')
    hook = launcher.prepare_hooked_map(mission, extra_rules=extra_rules)
    if hook is None:
        raise AssertionError('No SHBD map for mode-switch buff audit')
    lines = (GENERATED_MAP_DIR / mission['scenario'].upper()).read_text(
        encoding='utf-8', errors='ignore'
    ).splitlines()
    registered = {
        str(type_id).upper()
        for type_id in section_value_map_preserve(
            lines, 'VehicleTypes'
        ).values()
    }
    for source_id, mode_id in linked_modes.items():
        source_clone = f'MORP{source_id}'
        mode_clone = f'MORP{mode_id}'
        if {source_clone.upper(), mode_clone.upper()} - registered:
            raise AssertionError(
                f'SHBD mode-switch clone registration missing for '
                f'{source_id}/{mode_id}'
            )
        source_values = section_value_map_preserve(lines, source_clone)
        mode_values = section_value_map_preserve(lines, mode_clone)
        if (
            source_values.get('Convert.Deploy') != mode_clone
            or mode_values.get('Convert.Deploy') != source_clone
        ):
            raise AssertionError(
                f'SHBD mode switch escapes buffed clones for '
                f'{source_id}/{mode_id}'
            )
        for unit_id, values in (
            (source_id, source_values),
            (mode_id, mode_values),
        ):
            native_weapons = {
                str(weapon_id).upper()
                for weapon_id in BUFF_TARGETS[unit_id].get('weapons', {})
            }
            cloned_weapon_ids = {
                str(value).upper()
                for key, value in values.items()
                if (
                    str(key).lower() in {
                        'primary', 'secondary', 'eliteprimary', 'elitesecondary',
                    }
                    or (
                        str(key).lower().startswith('weapon')
                        and str(key).lower().removeprefix('weapon').isdigit()
                    )
                    or (
                        str(key).lower().startswith('eliteweapon')
                        and str(key).lower().removeprefix('eliteweapon').isdigit()
                    )
                )
            }
            leaked_weapons = native_weapons.intersection(cloned_weapon_ids)
            if leaked_weapons:
                raise AssertionError(
                    f'SHBD {unit_id} mode retained unbuffed weapon(s): '
                    + ', '.join(sorted(leaked_weapons))
                )

    building_registered = {
        str(type_id).upper()
        for type_id in section_value_map_preserve(
            lines, 'BuildingTypes'
        ).values()
    }
    for source_id, mode_id in deployed_modes.items():
        source_clone = f'MORP{source_id}'
        mode_clone = f'MORP{mode_id}'
        if source_clone.upper() not in registered:
            raise AssertionError(f'SHBD lacks registered {source_clone}')
        if mode_clone.upper() not in building_registered:
            raise AssertionError(f'SHBD lacks registered {mode_clone}')
        source_values = section_value_map_preserve(lines, source_clone)
        mode_values = section_value_map_preserve(lines, mode_clone)
        if (
            source_values.get('DeploysInto') != mode_clone
            or mode_values.get('UndeploysInto') != source_clone
        ):
            raise AssertionError(
                f'SHBD deploy switch escapes buffed clones for '
                f'{source_id}/{mode_id}'
            )
        for key in ('Primary', 'ElitePrimary'):
            weapon_id = str(mode_values.get(key) or '')
            if not weapon_id.upper().startswith('MORW'):
                raise AssertionError(
                    f'SHBD {mode_id} {key} retained unbuffed {weapon_id!r}'
                )
            weapon_values = section_value_map_preserve(lines, weapon_id)
            if not {'Damage', 'Range', 'ROF'}.issubset(weapon_values):
                raise AssertionError(
                    f'SHBD {mode_id} {key} lacks all three weapon buffs'
                )

    root_map = Path(hook['root_map'])
    if root_map.is_file() and is_generated_hooked_map(root_map):
        root_map.unlink()

    # SHAND disables both native Colossus mode links. The separately earned
    # clones must restore the installed two-way graph, including the runtime
    # secondary form which has no committed MORP template of its own.
    mission = next(mission for mission in missions if mission['code'] == 'SHAND')
    hook = launcher.prepare_hooked_map(mission, extra_rules=extra_rules)
    if hook is None:
        raise AssertionError('No SHAND map for disabled mode-switch audit')
    lines = (GENERATED_MAP_DIR / mission['scenario'].upper()).read_text(
        encoding='utf-8', errors='ignore'
    ).splitlines()
    source_values = section_value_map_preserve(lines, 'MORPDEVO')
    mode_values = section_value_map_preserve(lines, 'MORPDEVOD')
    if (
        source_values.get('Convert.Deploy') != 'MORPDEVOD'
        or mode_values.get('Convert.Deploy') != 'MORPDEVO'
    ):
        raise AssertionError('SHAND Colossus clone mode switch is not reversible')
    root_map = Path(hook['root_map'])
    if root_map.is_file() and is_generated_hooked_map(root_map):
        root_map.unlink()


def _assert_nanofiber_mutation_damage(missions):
    """Ensure every mutation stage survives extreme health/armor stacks."""
    from randomizer.rewards.catalogue import BUFF_TARGETS

    source_ids = ('KNIGHT', 'BANE', 'CLAIR', 'ZORB', 'COVE', 'HUNTR', 'SYNC')
    reward_by_name = {
        reward.get('name'): reward
        for reward in REWARD_POOL
        if reward.get('name')
    }
    reward_names = ['Nanofiber Sync Power']
    for source_id in source_ids:
        label = BUFF_TARGETS[source_id]['label']
        reward_names.append(f'{label} Access')
        reward_names.extend([f'{label} Reinforced Frames I'] * 30)
        reward_names.extend([f'{label} Armor Plating I'] * 30)

    launcher = _AuditLauncher(reward_mode='Chaos')
    launcher.player_rewards = [
        canonical_reward(reward_by_name[name]) for name in reward_names
    ]
    allowed = unlocked_reward_tech_ids(launcher.player_rewards)
    extra_rules = launcher.map_rules_for_launch(
        allowed_unlocked_tech_ids=allowed
    )
    mission = next(
        mission for mission in missions if mission['code'] == 'AEAGLESFLY'
    )
    for section, values in launcher.mission_required_launch_rules(
        mission
    ).items():
        extra_rules.setdefault(section, {}).update(values)
    hook = launcher.prepare_hooked_map(mission, extra_rules=extra_rules)
    if hook is None:
        raise AssertionError('No AEAGLESFLY map for Nanofiber audit')
    lines = (GENERATED_MAP_DIR / mission['scenario'].upper()).read_text(
        encoding='utf-8', errors='ignore'
    ).splitlines()
    for stage in range(1, 8):
        weapon = section_value_map_preserve(lines, f'MORNano{stage}W')
        warhead = section_value_map_preserve(lines, f'MORNano{stage}WH')
        expected = {
            f'Versus.MORNanoArmor{stage}': '100%',
            'AffectsAllies': 'yes',
            'AffectsEnemies': 'yes',
            'AffectsOwner': 'yes',
        }
        if (
            int(weapon.get('Damage', '0')) < 2000
            or 'RelativeDamage' in warhead
            or 'RelativeDamage.Infantry' in warhead
            or any(
                warhead.get(key) != value for key, value in expected.items()
            )
        ):
            raise AssertionError(
                f'AEAGLESFLY Nanofiber stage {stage} lacks fixed lethal damage'
            )
    root_map = Path(hook['root_map'])
    if root_map.is_file() and is_generated_hooked_map(root_map):
        root_map.unlink()


def _assert_taciturn_tier_three_weapon_clone(missions):
    mission = next(mission for mission in missions if mission['code'] == 'ETACI')
    launcher = _AuditLauncher(
        reward_mode='Standard',
        progression_mode='Shop Mode',
        enemy_effect_ids={'tier3_damage'},
    )
    allowed = unlocked_reward_tech_ids(launcher.player_rewards)
    extra_rules = launcher.map_rules_for_launch(
        allowed_unlocked_tech_ids=allowed
    )
    for section, values in launcher.mission_required_launch_rules(
        mission
    ).items():
        extra_rules.setdefault(section, {}).update(values)
    hook = launcher.prepare_hooked_map(mission, extra_rules=extra_rules)
    if hook is None:
        raise AssertionError('No ETACI map for Tier 3 enemy weapon audit')
    generated_path = GENERATED_MAP_DIR / mission['scenario'].upper()
    lines = generated_path.read_text(
        encoding='utf-8', errors='ignore'
    ).splitlines()
    weapon_ids = [
        str(value)
        for value in section_value_map_preserve(lines, 'WeaponTypes').values()
        if str(value).upper() == 'MORE3TTNKTANKBOLT'
    ]
    if len(weapon_ids) != 1:
        raise AssertionError(
            'ETACI Tier 3 damage audit did not create one TankBolt clone'
        )
    weapon = section_value_map_preserve(lines, weapon_ids[0])
    if (
        weapon.get('Projectile') != 'NotbounceEMP'
        or weapon.get('Warhead') != 'ElectricTank2'
    ):
        raise AssertionError(
            f'ETACI enemy weapon {weapon_ids[0]} lacks complete authored rules'
        )
    root_map = Path(hook['root_map'])
    if root_map.is_file() and is_generated_hooked_map(root_map):
        root_map.unlink()


def _assert_reality_engineering_team_clone(missions):
    mission = next(
        mission for mission in missions if mission['code'] == 'EREALITY'
    )
    launcher = _AuditLauncher(
        reward_mode='Standard',
        progression_mode='Shop Mode',
    )
    launcher.player_rewards = [
        canonical_reward(reward)
        for reward in REWARD_POOL
        if reward.get('name') == 'Engineering Team Power'
    ]
    if len(launcher.player_rewards) != 1:
        raise AssertionError('Engineering Team reward is not unique')
    allowed = unlocked_reward_tech_ids(launcher.player_rewards)
    extra_rules = launcher.map_rules_for_launch(
        allowed_unlocked_tech_ids=allowed
    )
    for section, values in launcher.mission_required_launch_rules(
        mission
    ).items():
        extra_rules.setdefault(section, {}).update(values)
    hook = launcher.prepare_hooked_map(mission, extra_rules=extra_rules)
    if hook is None:
        raise AssertionError('No EREALITY map for Engineering Team audit')
    generated_path = GENERATED_MAP_DIR / mission['scenario'].upper()
    lines = generated_path.read_text(
        encoding='utf-8', errors='ignore'
    ).splitlines()
    sections = all_section_value_maps_preserve(lines)
    powers = [
        values for values in sections.values()
        if values.get('Name') == 'Engineering Team'
        and values.get('ParaDrop.Types')
    ]
    if len(powers) != 1:
        raise AssertionError(
            f'EREALITY generated {len(powers)} Engineering Team powers'
        )
    payload_id = str(powers[0]['ParaDrop.Types']).upper()
    if payload_id == 'SENGINEER':
        raise AssertionError('EREALITY Engineering Team uses invisible SENGINEER')
    infantry_ids = {
        str(value).upper()
        for value in section_value_map_preserve(
            lines, 'InfantryTypes'
        ).values()
    }
    payload = section_value_map_preserve(lines, payload_id)
    if payload_id not in infantry_ids or not payload:
        raise AssertionError(
            f'EREALITY Engineering Team clone {payload_id} is unregistered'
        )
    if (
        str(payload.get('Image', '')).upper() != 'ENGINEER'
        or str(payload.get('Selectable', 'yes')).lower() == 'no'
        or str(payload.get('Insignificant', 'no')).lower() == 'yes'
    ):
        raise AssertionError(
            f'EREALITY Engineering Team clone {payload_id} is not selectable'
        )
    native = section_value_map_preserve(lines, 'SENGINEER')
    if (
        str(native.get('Image', '')).lower() != 'dummy'
        or str(native.get('Selectable', '')).lower() != 'no'
    ):
        raise AssertionError('EREALITY native scripted SENGINEER was rewritten')
    root_map = Path(hook['root_map'])
    if root_map.is_file() and is_generated_hooked_map(root_map):
        root_map.unlink()


def _assert_powerhouse_waves(source_path, generated_path, mission, applications):
    """Audit real campaign wave composition, ownership and authored scripts."""
    source = {
        str(name).lower(): {str(key).lower(): value for key, value in values.items()}
        for name, values in all_section_value_maps_preserve(
            Path(source_path).read_text(encoding='utf-8', errors='ignore').splitlines()
        ).items()
    }
    generated = {
        str(name).lower(): {str(key).lower(): value for key, value in values.items()}
        for name, values in all_section_value_maps_preserve(
            generated_path.read_text(encoding='utf-8', errors='ignore').splitlines()
        ).items()
    }
    entries = [entry for entry in applications if entry.get('effect_id') == 'powerhouse']
    if (
        mission.get('no_build') or mission.get('true_no_build')
        or mission.get('build_classification') in {'true_no_build', 'no_build_production'}
    ) and entries:
        raise AssertionError(f'{mission["code"]}: no-build waves were expanded')

    def members(taskforce):
        counts = Counter()
        for key, value in taskforce.items():
            if str(key).isdigit():
                count, unit = str(value).split(',')
                counts[unit.strip().upper()] += int(count)
        return counts

    for entry in entries:
        team_id = entry['target'].split(' / ', 1)[0].lower()
        if entry.get('application_kind') in {'companion', 'production'}:
            team = generated[team_id]
            template = source[entry['source_team_id'].lower()]
            if team_id in source or not team_id.startswith('morest'):
                raise AssertionError(f'{mission["code"]}: special team overwrites an authored team')
            if team['house'] != template['house']:
                raise AssertionError(f'{mission["code"]}: special team has wrong house')
            if team.get('tag', '').strip().lower() not in {'', 'none', '<none>'}:
                raise AssertionError(f'{mission["code"]}: special team inherited a mission trigger')
            if generated[team['script'].lower()].get('0') != '11,15':
                raise AssertionError(f'{mission["code"]}: special team lacks Hunt orders')
            counts = members(generated[team['taskforce'].lower()])
            if counts != Counter(entry['added_unit_ids']):
                raise AssertionError(f'{mission["code"]}: special team members differ from receipt')
            if team_id not in {str(value).lower() for value in generated['teamtypes'].values()}:
                raise AssertionError(f'{mission["code"]}: special team is not registered')
            for actor_id in entry['added_unit_ids']:
                actor = generated[actor_id.lower()]
                registered = {str(value).lower() for registry in ('infantrytypes', 'vehicletypes')
                              for value in generated.get(registry, {}).values()}
                if actor_id.lower() not in registered or int(actor.get('strength', '0')) <= 0:
                    raise AssertionError(f'{mission["code"]}: unregistered or invulnerable special actor')
                if not any(actor.get(key, '').lower() not in {'', 'none', '<none>'}
                           for key in ('primary', 'secondary', 'weapon1')):
                    raise AssertionError(f'{mission["code"]}: unarmed special actor')
                if actor.get('passengers') != '0' or actor.get('canpassiveaquire') != 'yes':
                    raise AssertionError(f'{mission["code"]}: special actor needs manual control/cargo')
                if entry['application_kind'] == 'production':
                    if (actor.get('buildlimit') != '1' or actor.get('techlevel') != '1'
                            or actor.get('requiredhouses') != entry['country']
                            or actor.get('prerequisite') in {None, '', 'none'}
                            or 'MORPOriginalGate'.lower() not in actor.get('prerequisite.negative', '').lower()):
                        raise AssertionError(f'{mission["code"]}: uncapped or ungated AI production')
                    if team['reinforce'] != 'no' or team['autocreate'] != 'yes' or team['max'] != '1':
                        raise AssertionError(f'{mission["code"]}: factory team is a free reinforcement')
                elif actor.get('techlevel') != '-1':
                    raise AssertionError(f'{mission["code"]}: wave-only actor became buildable')
            continue
        original_team = source[team_id]
        team = generated[team_id]
        if original_team.get('tag', '').strip().lower() not in {'', 'none', '<none>'}:
            raise AssertionError(f'{mission["code"]}/{team_id}: expanded a tagged story team')
        original_id = original_team['taskforce'].lower()
        clone_id = team['taskforce'].lower()
        if clone_id == original_id or not clone_id.startswith('moretf'):
            raise AssertionError(f'{mission["code"]}/{team_id}: wave uses shared TaskForce')
        if clone_id not in {
            str(value).lower() for value in generated.get('taskforces', {}).values()
        }:
            raise AssertionError(f'{mission["code"]}/{team_id}: unregistered wave TaskForce')
        original_counts = members(source[original_id])
        final_counts = members(generated[clone_id])
        if original_counts - final_counts:
            raise AssertionError(f'{mission["code"]}/{team_id}: original wave members removed')
        expected_additions = Counter(entry['added_unit_ids'])
        if final_counts - original_counts != expected_additions:
            raise AssertionError(f'{mission["code"]}/{team_id}: incorrect extra wave members')
        if entry['added_unit_count'] not in {1, 2} or int(team['veteranlevel']) < 2:
            raise AssertionError(f'{mission["code"]}/{team_id}: invalid wave strength or veterancy')
        for field in ('house', 'script', 'waypoint', 'reinforce', 'droppod', 'transportwaypoint'):
            if team.get(field) != original_team.get(field):
                raise AssertionError(f'{mission["code"]}/{team_id}: authored {field} changed')
        for other_id in generated.get('teamtypes', {}).values():
            other = generated.get(str(other_id).lower(), {})
            if str(other_id).lower() != team_id and other.get('taskforce', '').lower() == clone_id:
                raise AssertionError(f'{mission["code"]}/{team_id}: wave clone shared with another team')
        if generated[clone_id].get('group') != source[original_id].get('group'):
            raise AssertionError(f'{mission["code"]}/{team_id}: authored TaskForce group changed')
    return Counter(entry.get('application_kind', 'wave') for entry in entries)


def _assert_powerhouse_progression(missions):
    """Check tier unlocks through actual campaign generation, not isolated rules."""
    from randomizer.maps.enemy_powerhouse_specials import HERO_UNITS_BY_FAMILY, SUPERUNITS_BY_FAMILY

    mission = next(mission for mission in missions if mission['code'] == 'SSIDE')
    heroes = {unit for pool in HERO_UNITS_BY_FAMILY.values() for unit in pool}
    bosses = {unit for pool in SUPERUNITS_BY_FAMILY.values() for bundle in pool for unit in bundle}
    for stage, difficulty, expected_level in (
        (1, 'Normal', 0), (4, 'Normal', 1), (8, 'Normal', 2),
        (1, 'Mental', 1), (4, 'Mental', 2),
    ):
        launcher = _AuditLauncher(enemy_effect_ids={'powerhouse'},
                                  powerhouse_stage=stage, difficulty=difficulty)
        hook = launcher.prepare_hooked_map(mission, extra_rules=launcher.map_rules_for_launch())
        entries = launcher.enemy_applications[mission['code']]
        sources = {unit for entry in entries for unit in entry.get('source_unit_ids', ())}
        assert bool(sources & heroes) == (expected_level >= 1), (stage, difficulty, sources)
        assert bool(sources & bosses) == (expected_level >= 2), (stage, difficulty, sources)
        assert any(entry.get('application_kind') == 'production' for entry in entries)
        _assert_powerhouse_waves(
            launcher.extract_campaign_map(mission['scenario']),
            GENERATED_MAP_DIR / mission['scenario'].upper(), mission, entries,
        )
        root_map = Path(hook['root_map'])
        if root_map.is_file() and is_generated_hooked_map(root_map):
            root_map.unlink()
    print('Enemy Powerhouses Shop stage 1/4/8 and Mental progression: passed', flush=True)
    signatures = []
    foehn_auxiliaries = Counter()
    for seed in ('POWERHOUSE-A', 'POWERHOUSE-B', 'POWERHOUSE-C', 'POWERHOUSE-A'):
        launcher = _AuditLauncher(enemy_effect_ids={'powerhouse'}, seed=seed)
        hook = launcher.prepare_hooked_map(mission, extra_rules=launcher.map_rules_for_launch())
        entries = launcher.enemy_applications[mission['code']]
        for entry in entries:
            if 'foehn' in entry.get('unit_families', ()):
                assert entry['enemy_family'] == 'allies'
                foehn_auxiliaries[entry['application_kind']] += 1
        signatures.append(tuple(
            (entry.get('application_kind'), tuple(entry.get('source_unit_ids', ())),
             tuple(entry.get('added_unit_ids', ())))
            for entry in entries
        ))
        _assert_powerhouse_waves(
            launcher.extract_campaign_map(mission['scenario']),
            GENERATED_MAP_DIR / mission['scenario'].upper(), mission, entries,
        )
        root_map = Path(hook['root_map'])
        if root_map.is_file() and is_generated_hooked_map(root_map):
            root_map.unlink()
    assert signatures[0] == signatures[-1]
    assert len(set(signatures)) > 1
    assert foehn_auxiliaries['companion'] and foehn_auxiliaries['production']
    print('Enemy Powerhouses seeded variety and repeat-launch determinism: passed', flush=True)
    print('Enemy Powerhouses Foehn auxiliaries in Allied SSIDE waves and factories: passed', flush=True)


def main():
    missions = parse_missions(BATTLE_CLIENT_INI)
    audit_final_mission_rewards(missions)
    if len(missions) != 97:
        raise AssertionError(f'Expected 97 campaign maps, found {len(missions)}')

    launcher = _AuditLauncher()
    allowed = unlocked_reward_tech_ids(launcher.player_rewards)
    extra_rules = launcher.map_rules_for_launch(
        allowed_unlocked_tech_ids=allowed
    )
    generated = []
    powerhouse_waves = Counter()
    powerhouse_sources = set()
    foehn_auxiliaries = Counter()
    try:
        for index, mission in enumerate(missions, 1):
            launch_rules = deepcopy(extra_rules)
            for section, values in launcher.mission_required_launch_rules(
                mission
            ).items():
                launch_rules.setdefault(section, {}).update(values)
            hook = launcher.prepare_hooked_map(
                mission, extra_rules=launch_rules
            )
            if hook is None:
                raise AssertionError(f'No generated map for {mission["code"]}')
            generated_path = GENERATED_MAP_DIR / mission['scenario'].upper()
            if not generated_path.is_file():
                raise AssertionError(f'Missing generated map {generated_path}')
            _assert_miner_docking(generated_path)
            _assert_campaign_vehicles(
                launcher.extract_campaign_map(mission['scenario']),
                generated_path,
                mission['code'],
            )
            powerhouse_waves.update(_assert_powerhouse_waves(
                launcher.extract_campaign_map(mission['scenario']),
                generated_path,
                mission,
                launcher.enemy_applications.get(mission['code'], ()),
            ))
            powerhouse_sources.update(
                unit for entry in launcher.enemy_applications.get(mission['code'], ())
                if entry.get('effect_id') == 'powerhouse'
                for unit in entry.get('source_unit_ids', ())
            )
            foehn_auxiliaries.update(
                (entry['enemy_family'], entry['application_kind'])
                for entry in launcher.enemy_applications.get(mission['code'], ())
                if 'foehn' in entry.get('unit_families', ())
                and entry.get('enemy_family') != 'foehn'
            )
            generated.append(generated_path)
            root_map = Path(hook['root_map'])
            if root_map.is_file() and is_generated_hooked_map(root_map):
                root_map.unlink()
            print(f'[{index:02d}/97] {mission["code"]}', flush=True)
        _assert_demolition_death_weapons(generated)
        _assert_targeted_contracts(generated)
        if not powerhouse_waves:
            raise AssertionError('Enemy Powerhouses did not expand any campaign wave')
        if not powerhouse_waves['companion'] or not powerhouse_waves['production']:
            raise AssertionError('Enemy Powerhouses did not add hero/boss companions and factory production')
        print(f'Enemy Powerhouses campaign teams: {dict(powerhouse_waves)} audited', flush=True)
        from randomizer.maps.enemy_powerhouse_specials import HERO_UNITS_BY_FAMILY, SUPERUNITS_BY_FAMILY
        for family, heroes in HERO_UNITS_BY_FAMILY.items():
            assert powerhouse_sources.intersection(heroes), f'{family}: no hero teams audited'
            bosses = {unit for bundle in SUPERUNITS_BY_FAMILY[family] for unit in bundle}
            assert powerhouse_sources.intersection(bosses), f'{family}: no superunit teams audited'
        assert {'STARDUSTB', 'DHANDL', 'DHANDR'} <= powerhouse_sources
        print('Enemy Powerhouses heroes and superunits for all four factions: passed', flush=True)
        for family in ('allies', 'soviets', 'epsilon'):
            for kind in ('companion', 'production'):
                assert foehn_auxiliaries[family, kind], f'{family}: no Foehn {kind} audited'
        print(f'Foehn auxiliaries under existing enemy factions: {dict(foehn_auxiliaries)} audited', flush=True)
        if launcher.enemy_applications.get('AWITHER') != []:
            raise AssertionError(
                'AWITHER received AI scaling despite its opening-safety policy'
            )
        if not any(
            'Skipped all configured AI scaling rewards for AWITHER:' in message
            for _error, message in launcher.logs
        ):
            raise AssertionError(
                'AWITHER AI-scaling safety exception was not reported'
            )
        _assert_all_mission_mcv_mode(
            missions,
            reward_mode='Standard',
            progression_mode='Mission List',
        )
        _assert_mermaid_mode_matrix(missions)
        _assert_reported_mission_mode_matrix(missions)
        _assert_enemy_power_cooldowns(missions)
        _assert_golden_gate_transport_factories(missions)
        _assert_mode_switch_buff_clones(missions, reward_mode='Chaos')
        _assert_mode_switch_buff_clones(missions, reward_mode='Standard')
        _assert_nanofiber_mutation_damage(missions)
        _assert_taciturn_tier_three_weapon_clone(missions)
        _assert_reality_engineering_team_clone(missions)
        from tools.check_reported_regressions import (
            check_bottleneck, check_fempire_yunru_and_ammo, check_noise,
            check_powerhouse_death_triggers, check_units,
        )
        mission_by_code = {mission['code']: mission for mission in missions}
        check_noise(mission_by_code, _AuditLauncher)
        check_units(mission_by_code, _AuditLauncher)
        check_fempire_yunru_and_ammo(mission_by_code, _AuditLauncher)
        check_bottleneck(mission_by_code, _AuditLauncher)
        check_powerhouse_death_triggers(mission_by_code, _AuditLauncher)
        if not any(
            'Applied composed Shop run clone modifiers:' in message
            for _error, message in launcher.logs
        ):
            raise AssertionError('Shop clone modifiers were never applied')
        _assert_powerhouse_progression(missions)
    finally:
        for mission in missions:
            root_map = BATTLE_CLIENT_INI.parents[1] / mission['scenario']
            if root_map.is_file() and is_generated_hooked_map(root_map):
                root_map.unlink()
    print(
        'All 97 campaign maps passed Chaos/Shop and Standard/Mission List '
        'MCV-chain audits plus Shop modifier/boon/Yuri/AI audit; '
        'Mermaid, Remnant, Parasomnia, Gridlock, Golden Gate, Nanofiber, Taciturn, '
        'and Reality focused checks passed.'
    )


def _assert_demolition_death_weapons(paths):
    from randomizer.maps.shop_modifiers import apply_shop_global_modifiers

    _names, installed = installed_rules_registry()
    for path in paths:
        rules = {}
        apply_shop_global_modifiers(rules, path.read_text().splitlines(), installed, {
            'shop_demolition_charges': 1,
            'shop_melee_fighters': 1,
            'shop_one_shot_one_kill': 1,
        })
        for unit, values in rules.items():
            death = values.get('DeathWeapon')
            if not death:
                continue
            weapon = installed[death]
            warhead = installed[weapon['Warhead']]
            assert warhead.get('Temporal', 'no') != 'yes', (path.name, unit, death)
            assert weapon.get('Spawner', 'no') != 'yes', (path.name, unit, death)
    print('All 97 generated maps: safe Demolition Charges death-weapon fallback', flush=True)


def audit_final_mission_rewards(missions):
    """Audit complete seed plans against the installed campaign catalogue."""
    from randomizer.generation.service import RunGenerator
    from randomizer.rewards.catalogue import check_rewards

    for mode in ('Grid Mode', 'Mission List', 'Classic'):
        for reward_mode in ('Standard', 'Chaos', 'Randomizer Arsenal'):
            for weighted in (False, True):
                settings = {
                    'progression_mode': mode, 'mission_goal': 15,
                    'generation': {'reward_mode': reward_mode},
                }
                if weighted:
                    settings['generation']['reward_weights'] = {
                        'main': {'unit_unlocks': 25, 'unit_buffs': 80},
                    }
                for restricted in (False, True):
                    settings['restrict_final_mission_rewards'] = restricted
                    generator = RunGenerator(settings, missions)
                    state = generator.generate('HEINKI-V144')
                    goal = (state['grid']['goal'] if mode == 'Grid Mode'
                            else state['mission_order'][-1])
                    rewards = [reward for check in state['mission_checks'][goal]
                               for reward in check_rewards(check)]
                    assert rewards, (mode, reward_mode, weighted)
                    if restricted and mode != 'Classic':
                        assert all(reward.get('kind') in {'buff', 'message'}
                                   for reward in rewards), (mode, reward_mode, weighted)
                    elif reward_mode != 'Randomizer Arsenal':
                        assert any(reward.get('kind') not in {'buff', 'message'}
                                   for reward in rewards), (mode, reward_mode, weighted)
                    # Frozen save policy overrides changed next-seed controls.
                    generator.state = state
                    generator._seed_generation_context = None
                    generator.config['restrict_final_mission_rewards'] = not restricted
                    assert bool(generator.final_mission_buff_only_codes(
                        state['mission_order'], mode, state.get('grid'),
                    )) == (restricted and mode != 'Classic')
                    # A legacy save with no flag must retain its existing policy.
                    state.pop('restrict_final_mission_rewards')
                    assert not generator.final_mission_buff_only_codes(
                        state['mission_order'], mode, state.get('grid'),
                    )
    for mode in ('Grid Mode', 'Mission List'):
        state = RunGenerator({
            'progression_mode': mode, 'mission_goal': 1,
            'generation': {'include_buff_rewards': False, 'include_power_buff_rewards': False},
        }, missions).generate('HEINKI-V144-ACCESS-ONLY')
        assert state['restrict_final_mission_rewards'] is True
        assert all(reward.get('max_rewards_achieved')
                   for checks in state['mission_checks'].values()
                   for check in checks for reward in check_rewards(check))
    print('Final mission rewards: default/weighted draws, Standard/Chaos/Arsenal, '
          'Grid/List/Classic, empty buff pools, disabled and frozen/legacy save policies passed', flush=True)


if __name__ == '__main__':
    main()
