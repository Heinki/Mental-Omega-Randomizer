"""Persistent state, player configuration, starters, and assistance."""

from pathlib import Path

from randomizer.progression.grid import required_goals

from randomizer.config.player import MISSION_EXCLUSION_KEYS, normalize_mission_exclusions
from randomizer.config.tuning import mission_assistance_stack_count
from randomizer.coop import feature
from randomizer.core.paths import BACKUP_DIR, state_path_for_mode
from .archipelago_state import normalize_archipelago_activation

from ._dependencies import (
    ARSENAL_FACTIONS,
    ARSENAL_MODE,
    ARSENAL_POWER_TYPES,
    ARSENAL_TIERS,
    ARSENAL_UNIT_TYPES,
    BUFF_TARGETS,
    BUFF_TYPES,
    CAMPAIGN_FILTERS,
    CHECK_SCHEMA_VERSION,
    DEFAULT_MISSION_GOAL,
    DEFAULT_REWARDS_PER_CHECK,
    DIFFICULTIES,
    EVA_VOICE_CHOICES,
    ENEMY_BUFF_DEFINITIONS,
    ENEMY_BUFF_BY_ID,
    ENEMY_REWARD_PLAN_VERSION,
    NEW_ENEMY_POWER_IDS,
    GAME_SPEEDS,
    MAIN_REWARD_WEIGHT_TYPES,
    MAX_REWARDS_PER_CHECK,
    PLAYER_COLORS,
    POWER_BUFF_TYPES,
    POWER_BUFF_WEIGHT_TYPES,
    PROGRESSION_MODES,
    REWARD_MODES,
    REWARD_POOL,
    STANDARD_STARTER_FAMILIES_BY_CAMPAIGN,
    STARTING_UNLOCKED_MISSIONS,
    STARTING_REWARD_TYPE_DEFINITIONS,
    STATE_PATH,
    atomic_write_json,
    check_rewards,
    clamp_reward_weight,
    create_grid,
    expanded_tier_one_defense_ids,
    concrete_tier_one_starter_ids,
    filedialog,
    linked_buff_variant_ids,
    log_event,
    logging,
    messagebox,
    normalize_assistance_units,
    normalize_access_limits,
    normalize_arsenal_settings,
    normalize_enemy_scaling_settings,
    plan_enemy_check_rewards,
    normalize_completed_checks,
    normalize_failure_stacks,
    normalize_reward_weights,
    normalize_starting_reward_count,
    normalize_starting_reward_types,
    normalize_starting_unlock_reward_names,
    random,
    random_chaos_tier_one_defense_ids,
    random_chaos_tier_one_unit_ids,
    select_tier_one_unit_variants,
    standard_tier_one_defense_markers,
    standard_tier_one_unit_markers,
    read_json_object,
    read_portable_settings,
    refresh_grid_states,
    save_config,
    tier_one_defense_ids,
    tier_one_unit_ids,
    traceback,
    UNIT_BUFF_WEIGHT_TYPES,
    valid_choice,
    write_portable_settings,
)
from randomizer.generation.state_controller import GenerationSettings

class StateController(GenerationSettings):
    def migrate_challenge_catalogue(self):
        """Upgrade a full legacy solo pool without replacing existing content."""
        if (self.coop_guest_connected() or self.challenge_launch_active()
                or not self.state or self.state.get('mission_category') != 'challenge'
                or self.state.get('challenge_catalogue_version') == 2):
            return
        from time import time_ns
        from randomizer.challenges.state import migrate_legacy_challenge_run

        previous = self.state
        try:
            result = migrate_legacy_challenge_run(self.state, self.missions, self.config)
            if result is None:
                return
            upgraded, added = result
            if added:
                atomic_write_json(
                    BACKUP_DIR / f'challenge-catalogue-v2-{time_ns()}.json',
                    self.state, indent=None,
                )
            self.state = upgraded
            self.save_state()
            if added:
                self.append_log(
                    f'Added {len(added)} previously house-filtered challenges. '
                    'Existing seed, rewards, grid positions and goal are preserved.'
                )
        except Exception:
            self.state = previous
            log_event('challenge_catalogue_migration_failed', level=logging.ERROR,
                      traceback=traceback.format_exc())
            self.append_log('Could not add legacy challenges; the saved run was retained.', error=True)

    def load_state(self):
        category = self.config.get('mission_category') or (
            'coop' if self.config.get('coop_mode') else 'campaign'
        )
        path = state_path_for_mode(category, self.config.get('coop_mode', False))
        if not path.exists():
            return {}
        try:
            loaded = read_json_object(path)
            restore = getattr(
                self, 'restore_archipelago_context_on_startup', None
            )
            if callable(restore):
                loaded, changed = restore(loaded)
                if changed:
                    atomic_write_json(path, loaded, indent=None)
            return loaded
        except Exception:
            log_event('state_load_failed', level=logging.ERROR, traceback=traceback.format_exc())
        return {}
    def migrate_state(self):
        if not self.state:
            return
        changed = normalize_archipelago_activation(self.state)
        ap_config = self.config.setdefault('archipelago', {})
        ap_enabled = bool(
            isinstance(self.state.get('archipelago'), dict)
            and self.state['archipelago'].get('enabled')
        )
        if bool(ap_config.get('enabled')) != ap_enabled:
            ap_config['enabled'] = ap_enabled
            save_config(self.config)
        reward_settings = self.state.get('reward_settings')
        enemy_stack_model_changed = False
        if isinstance(reward_settings, dict):
            enemy_source = reward_settings.get('enemy_scaling')
            try:
                enemy_stack_model_changed = int(
                    (enemy_source or {}).get('stack_model_version', 1)
                ) < 6
            except (AttributeError, TypeError, ValueError):
                enemy_stack_model_changed = True
            if enemy_stack_model_changed and isinstance(enemy_source, dict):
                allowed = enemy_source.get('allowed_buff_ids')
                if isinstance(allowed, list) and '*' not in allowed:
                    for effect_id in NEW_ENEMY_POWER_IDS:
                        if effect_id not in allowed:
                            allowed.append(effect_id)
            normalized_enemy = normalize_enemy_scaling_settings(
                enemy_source
            )
            if reward_settings.get('enemy_scaling') != normalized_enemy:
                reward_settings['enemy_scaling'] = normalized_enemy
                changed = True
        if self.state.get('reward_mode') == 'Chaos (Experimental)':
            self.state['reward_mode'] = 'Chaos'
            changed = True
        if 'unlock_all_rewards_after_final_grid_mission' not in self.state:
            # Older Grid builds always released every pending check at the
            # goal. That behavior was the source of apparent unauthorized
            # unlocks. Undo only those release flags; completed checks remain
            # unlocked and retain their legitimate rewards.
            cleared_releases = 0
            if self.state.get('progression_mode') == 'Grid Mode':
                for checks in self.state.get('mission_checks', {}).values():
                    for check in checks:
                        if check.get('released') and not check.get('unlocked'):
                            check.pop('released', None)
                            cleared_releases += 1
            self.state['unlock_all_rewards_after_final_grid_mission'] = False
            changed = True
            if cleared_releases:
                log_event(
                    'legacy_grid_automatic_rewards_revoked',
                    seed=self.state.get('seed', ''),
                    cleared_checks=cleared_releases,
                )
        if 'mission_goal' not in self.state:
            self.state['mission_goal'] = len(self.state.get('mission_order', [])) or DEFAULT_MISSION_GOAL
            changed = True
        if 'use_act_based_reward_multipliers' not in self.state:
            # Mission multipliers predate this switch. Legacy runs keep their
            # existing Act-based reward plan.
            self.state['use_act_based_reward_multipliers'] = True
            changed = True
        if (
            self.state.get('progression_mode') == 'Grid Mode'
            and isinstance(self.state.get('grid'), dict)
            and not self.archipelago_run_active()
        ):
            removed_rewards = self.restore_limited_grid_goal_rewards()
            if removed_rewards:
                # Schema migration may use the persisted earned list when the
                # seed had no starting rewards.
                self.state['earned_rewards'] = self.earned_rewards_from_checks()
                changed = True
                log_event(
                    'legacy_grid_arsenal_rewards_removed',
                    seed=self.state.get('seed', ''),
                    removed_rewards=removed_rewards,
                )
        old_earned = self.earned_rewards_from_checks(include_starting=False) if self.state.get('starting_rewards') and self.state.get('mission_checks') else self.state.get('earned_rewards', [])
        old_queue = self.state.get('reward_queue', [])
        discard_old_reward_history = False
        if any('spawn' in reward for reward in old_earned + old_queue):
            discard_old_reward_history = True
            old_earned = []
            old_queue = []
            self.state['earned_rewards'] = []
            self.state['reward_queue'] = []
            changed = True
        previous_schema = self.state.get('check_schema_version')
        schema_changed = previous_schema != CHECK_SCHEMA_VERSION
        preserve_reward_history = (
            previous_schema in {16, 17} and not discard_old_reward_history
        )
        if self.missions and (schema_changed or 'mission_checks' not in self.state):
            self.state['mission_checks'] = self.build_mission_checks(
                self.state.get('mission_order', []),
                self.state.get('seed', ''),
                (
                    old_earned
                    if not schema_changed or preserve_reward_history
                    else []
                ),
                self.state.get('completed_missions', []),
                preserved_checks=(
                    self.state.get('mission_checks', {})
                    if not schema_changed or preserve_reward_history
                    else {}
                ),
                rewards_per_check=self.state.get('rewards_per_check', DEFAULT_REWARDS_PER_CHECK),
                rewards_on_victory_only=bool(
                    self.state.get('rewards_on_victory_only', False)
                ),
                use_act_based_reward_multipliers=bool(
                    self.state.get('use_act_based_reward_multipliers', True)
                ),
                progression_mode=self.state.get('progression_mode'),
                grid=self.state.get('grid'),
                starting_rewards=self.state.get('starting_rewards', []),
            )
            self.state['earned_rewards'] = self.earned_rewards_from_checks()
            self.state['reward_queue'] = [
                reward
                for code in self.state.get('mission_order', [])
                for check in self.state['mission_checks'].get(code, [])
                for reward in check_rewards(check)
            ]
            self.state['check_schema_version'] = CHECK_SCHEMA_VERSION
            changed = True
        for legacy_key in (
            'enemy_progress_plan',
            'enemy_progress_earned',
            'enemy_progress_requested',
        ):
            if legacy_key in self.state:
                self.state.pop(legacy_key, None)
                changed = True
        enemy_plan = self.state.get('enemy_reward_plan')
        valid_check_targets = {
            (str(code), str(check.get('id')))
            for code in self.state.get('mission_order', ())
            for check in self.state.get('mission_checks', {}).get(code, ())
            if isinstance(check, dict) and check.get('id')
        }
        enemy_plan_valid = (
            self.state.get('enemy_reward_plan_version')
            == ENEMY_REWARD_PLAN_VERSION
            and isinstance(enemy_plan, list)
            and all(
                isinstance(entry, dict)
                and (str(entry.get('mission')), str(entry.get('check_id')))
                in valid_check_targets
                and isinstance(entry.get('reward'), dict)
                and str(
                    entry.get('reward', {}).get('enemy_effect_id') or ''
                ) in ENEMY_BUFF_BY_ID
                for entry in enemy_plan
            )
        )
        if not enemy_plan_valid:
            self.state['enemy_reward_plan'] = plan_enemy_check_rewards(
                self.state.get('seed', ''),
                self.state.get('reward_settings', {}).get('enemy_scaling'),
                REWARD_POOL,
                self.state.get('mission_order', ()),
                self.state.get('mission_checks', {}),
            )
            self.state['enemy_reward_plan_version'] = (
                ENEMY_REWARD_PLAN_VERSION
            )
            changed = True
        if enemy_stack_model_changed:
            self.state['enemy_reward_applications'] = {}
            changed = True
        application_records = self.state.get('enemy_reward_applications')
        if isinstance(application_records, dict):
            filtered_records = {
                code: [
                    item for item in applications
                    if isinstance(item, dict)
                    and str(item.get('effect_id') or '') in ENEMY_BUFF_BY_ID
                ]
                for code, applications in application_records.items()
                if isinstance(applications, list)
            }
            if filtered_records != application_records:
                self.state['enemy_reward_applications'] = filtered_records
                changed = True
        changed = normalize_completed_checks(self.state) or changed
        changed = normalize_failure_stacks(self.state) or changed
        changed = normalize_assistance_units(self.state, BUFF_TARGETS) or changed
        completed = self.state['completed_missions']
        if self.state.get('progression_mode') == 'Grid Mode' and isinstance(self.state.get('grid'), dict):
            existing_grid = self.state['grid']
            if existing_grid.get('layout_version') != 3:
                try:
                    self.state['grid'] = create_grid(
                        self.state.get('mission_order', []),
                        bool(existing_grid.get('two_start_positions')),
                    )
                    changed = True
                except ValueError:
                    log_event(
                        'grid_layout_migration_failed',
                        level=logging.ERROR,
                        traceback=traceback.format_exc(),
                    )
            before = {
                code: node.get('state')
                for code, node in self.state['grid'].get('nodes', {}).items()
            }
            after = refresh_grid_states(
                self.state['grid'],
                completed,
                unlock_all_after_goal=bool(
                    self.state.get(
                        'unlock_all_rewards_after_final_grid_mission', False
                    )
                ),
            )
            if after != before:
                changed = True
            goal_code = self.state['grid'].get('goal')
            if (
                set(required_goals(self.state['grid'])).issubset(completed)
                and not self.archipelago_run_active()
                and self.state.get(
                    'unlock_all_rewards_after_final_grid_mission', False
                )
            ):
                released_rewards, released_checks = self.release_remaining_grid_rewards()
                if released_checks:
                    changed = True
                    log_event(
                        'grid_goal_rewards_released_on_migration',
                        seed=self.state.get('seed', ''),
                        goal_code=goal_code,
                        released_rewards=len(released_rewards),
                        released_checks=len(released_checks),
                    )

        if changed:
            self.state['earned_rewards'] = self.earned_rewards_from_checks()
            self.save_state()

    def save_state(self, *, durable=False):
        if self.coop_guest_connected():
            return
        self.__dict__.pop('_active_reward_settings_cache', None)
        self.__dict__.pop('_canonical_earned_rewards_cache', None)
        self.__dict__.pop('_unlock_dashboard_sources_cache', None)
        self.__dict__.pop('_configured_reward_pool_cache', None)
        self._enemy_buffs_view_dirty = True
        category = self.state.get('mission_category') or (
            'coop' if self.state.get('coop_mode') else 'campaign'
        )
        path = state_path_for_mode(category, self.state.get('coop_mode', False))
        atomic_write_json(path, self.state, indent=None, durable=durable)
        self.coop_publish_state()


    def current_reward_settings(self):
        if 'randomize_unit_access_var' not in self.__dict__:
            return self.config_reward_settings()
        all_faction_mode = self.reward_mode_var.get() in {'Chaos', ARSENAL_MODE}
        randomize_access = all_faction_mode or bool(self.randomize_unit_access_var.get())
        access_limits = normalize_access_limits({
            'enabled': self.limit_access_rewards_var.get(),
            'units': self.unit_access_limit_var.get(),
            'powers': self.power_access_limit_var.get(),
        })
        arsenal_settings = normalize_arsenal_settings({
            'factions': [
                faction for faction in ARSENAL_FACTIONS
                if self.arsenal_faction_vars[faction].get()
            ],
            'roster_sizes': {
                tier: {
                    unit_type: self.arsenal_roster_size_vars[tier][unit_type].get()
                    for unit_type in ARSENAL_UNIT_TYPES
                }
                for tier in ARSENAL_TIERS
            },
            'power_counts': {
                power_type: self.arsenal_power_count_vars[power_type].get()
                for power_type in ARSENAL_POWER_TYPES
            },
        })
        start_with_tier_one_units = bool(self.start_with_tier_one_units_var.get())
        start_with_tier_one_defenses = bool(
            self.start_with_tier_one_defenses_var.get()
        )
        include_defensive_buildings = bool(self.include_defensive_buildings_var.get())
        include_special_buildings = bool(self.include_special_buildings_var.get())
        include_special_rewards = bool(self.include_special_rewards_var.get())
        unlimited_hero_units = bool(self.unlimited_hero_units_var.get())
        unlimited_buildings = bool(self.unlimited_buildings_var.get())
        share_chaos_role_buffs = bool(self.share_chaos_role_buffs_var.get())
        buff_allied_helpers = bool(self.buff_allied_helpers_var.get())
        failure_assistance = (
            self.selected_mission_category() != 'challenge'
            and bool(self.failure_assistance_var.get())
        )
        include_buffs = bool(self.include_buff_rewards_var.get())
        include_superweapons = bool(self.include_superweapon_rewards_var.get())
        include_secondary_superweapons = bool(self.include_secondary_superweapon_rewards_var.get())
        include_aid_powers = bool(self.include_aid_power_rewards_var.get())
        include_power_buffs = bool(self.include_power_buff_rewards_var.get())
        enabled_buff_types = [
            buff_type['id']
            for buff_type in BUFF_TYPES
            if self.buff_type_vars[buff_type['id']].get()
        ]
        enabled_power_buff_types = [
            buff_type['id']
            for buff_type in POWER_BUFF_TYPES
            if self.power_buff_type_vars[buff_type['id']].get()
        ]
        reward_weights = normalize_reward_weights({
            'main': {
                definition['id']: clamp_reward_weight(
                    self.main_reward_weight_vars[definition['id']].get()
                )
                for definition in MAIN_REWARD_WEIGHT_TYPES
            },
            'unit_buffs': {
                weight_id: clamp_reward_weight(
                    self.unit_buff_weight_vars[weight_id].get()
                )
                for weight_id, _label in UNIT_BUFF_WEIGHT_TYPES
            },
            'power_buffs': {
                weight_id: clamp_reward_weight(
                    self.power_buff_weight_vars[weight_id].get()
                )
                for weight_id, _label in POWER_BUFF_WEIGHT_TYPES
            },
        })
        try:
            enemy_maximum_total_buffs = (
                self.enemy_maximum_total_buffs_var.get()
            )
        except Exception:
            enemy_maximum_total_buffs = 0
        enemy_scaling = normalize_enemy_scaling_settings({
            'maximum_total_buffs': enemy_maximum_total_buffs,
            'allowed_buff_ids': [
                definition['id'] for definition in ENEMY_BUFF_DEFINITIONS
                if self.enemy_buff_enabled_vars[definition['id']].get()
            ],
            'caps': {
                definition['id']:
                    self.enemy_buff_cap_vars[definition['id']].get()
                for definition in ENEMY_BUFF_DEFINITIONS
            },
        })
        return {
            'arsenal': arsenal_settings,
            'randomize_unit_access': randomize_access,
            'access_limits': access_limits,
            'start_with_tier_one_units': start_with_tier_one_units,
            'start_with_tier_one_defenses': start_with_tier_one_defenses,
            'starting_reward_count': normalize_starting_reward_count(self.starting_reward_count_var.get()),
            'starting_reward_types': normalize_starting_reward_types([
                definition['id']
                for definition in STARTING_REWARD_TYPE_DEFINITIONS
                if self.starting_reward_type_vars[definition['id']].get()
            ]),
            'starting_unlock_rewards': self.canonical_starting_unlock_names(),
            'include_defensive_buildings': include_defensive_buildings,
            'include_special_buildings': include_special_buildings,
            'include_special_rewards': include_special_rewards,
            'unlimited_hero_units': unlimited_hero_units,
            'unlimited_buildings': unlimited_buildings,
            'share_chaos_role_buffs': share_chaos_role_buffs,
            'buff_allied_helpers': buff_allied_helpers,
            'failure_assistance': failure_assistance,
            'include_buff_rewards': include_buffs,
            'include_superweapon_rewards': include_superweapons,
            'include_secondary_superweapon_rewards': include_secondary_superweapons,
            'include_aid_power_rewards': include_aid_powers,
            'include_power_buff_rewards': include_power_buffs,
            'enabled_reward_types': [
                reward_type
                for reward_type, enabled in (
                    ('access', randomize_access),
                    ('buff', include_buffs),
                    ('superweapon', include_superweapons),
                    ('secondary_superweapon', include_secondary_superweapons),
                    ('aid_power', include_aid_powers),
                    ('power_buff', include_power_buffs),
                )
                if enabled
            ],
            'enabled_buff_types': enabled_buff_types,
            'excluded_unit_access_ids': sorted(self.excluded_unit_access_ids),
            'excluded_superweapon_ids': sorted(self.excluded_superweapon_ids),
            'excluded_unit_buff_types': {
                unit_id: sorted(buff_types)
                for unit_id, buff_types in sorted(self.excluded_unit_buff_types.items())
                if buff_types
            },
            'enabled_power_buff_types': enabled_power_buff_types,
            'excluded_power_buff_types': {
                power_id: sorted(buff_types)
                for power_id, buff_types in sorted(
                    self.excluded_power_buff_types.items()
                )
                if buff_types
            },
            'reward_weights': reward_weights,
            'enemy_scaling': enemy_scaling,
        }













    def failure_assistance_enabled(self):
        return bool(self.active_reward_settings().get('failure_assistance', False))

    def mission_failure_stack(self, code):
        if not self.state or not code:
            return 0
        return mission_assistance_stack_count(
            self.state.get('mission_failure_stacks', {}).get(code, 0)
        )

    def cache_mission_assistance_units(self, code, unit_ids):
        if not self.state or not code or code not in self.state.get('mission_order', []):
            return
        normalized = sorted({
            str(unit_id).upper()
            for unit_id in unit_ids
            if BUFF_TARGETS.get(str(unit_id).upper(), {}).get('category')
            in {'infantry', 'units', 'aircraft'}
        })
        cached = self.state.setdefault('mission_assistance_units', {})
        if cached.get(code) == normalized:
            return
        if normalized:
            cached[code] = normalized
        else:
            cached.pop(code, None)
        self.save_state()

    def record_failed_mission_attempt(self, code, source):
        if (
            not self.state
            or not self.failure_assistance_enabled()
            or not code
            or code not in self.state.get('mission_order', [])
            or self.is_mission_complete(code)
        ):
            return False

        stacks = self.state.setdefault('mission_failure_stacks', {})
        current_stack = self.mission_failure_stack(code)
        next_stack = mission_assistance_stack_count(current_stack + 1)
        if next_stack == current_stack:
            return False
        stacks[code] = next_stack
        self.save_state()
        self.append_log(
            f'{source}: {code} now has {next_stack} retry assistance stack(s). '
            'They will apply the next time this mission is launched.'
        )
        log_event(
            'mission_failure_assistance_added',
            seed=self.state.get('seed', ''),
            code=code,
            source=source,
            stacks=next_stack,
        )
        self.refresh_grid_tiles({code})
        self.refresh_progress_view()
        return True

    def randomizer_launch_active(self):
        return bool(self.state)

    def active_launch_seed(self):
        return str(self.state.get('seed', '')) if self.state else ''

    def active_launch_campaign_filter(self):
        if self.state:
            return str(self.state.get('campaign_filter', ''))
        return self.campaign_var.get() if hasattr(self, 'campaign_var') else ''

    def launch_state_document(self):
        return self.state

    def active_starting_rewards_for_report(self):
        return list(self.state.get('starting_rewards', ())) if self.state else []

    def active_progression_rewards_for_report(self):
        if not self.state:
            return []
        return list(self.earned_rewards_from_checks(include_starting=False))


    def act_reward_multipliers_enabled(self):
        generation_context = self.__dict__.get('_seed_generation_context') or {}
        if 'use_act_based_reward_multipliers' in generation_context:
            return bool(generation_context['use_act_based_reward_multipliers'])
        if self.state:
            return bool(
                self.state.get('use_act_based_reward_multipliers', True)
            )
        if hasattr(self, 'use_act_reward_multipliers_var'):
            return bool(self.use_act_reward_multipliers_var.get())
        return bool(self.config.get('use_act_based_reward_multipliers', True))

    def save_launcher_config(self, seed, mission_goal, rewards_per_check):
        self.config['mission_category'] = self.selected_mission_category()
        self.config['challenge_player_count'] = self.selected_challenge_player_count()
        self.config['challenge_country'] = self.challenge_country_var.get()
        self.store_challenge_local_options()
        self.config['coop_mode'] = bool(
            feature.COOP_FEATURE_ENABLED and self.coop_mode_var.get()
        )
        self.config['dark_mode'] = bool(self.dark_mode_var.get())
        self.config['hide_reward_details'] = bool(self.hide_reward_details_var.get())
        self.config['hide_locked_grid_missions'] = bool(
            self.hide_locked_grid_missions_var.get()
        )
        self.config['seed'] = seed
        self.config['campaign_filter'] = self.campaign_var.get()
        self.config['mission_goal'] = mission_goal
        self.config['progression_mode'] = self.progression_mode_var.get()
        self.config.pop('grid_width', None)
        self.config.pop('grid_height', None)
        required = self.required_victory_missions_var.get().strip()
        from randomizer.progression.grid import normalize_required_count
        normalize_required_count(required, max(1, mission_goal))
        self.config['required_victory_missions'] = 'All' if required.lower() == 'all' else int(required)
        self.config['mission_unlock_mode'] = self.mission_unlock_mode_var.get()
        # The launcher chooses the balanced completion gate for every new room.
        # Existing connected rooms keep their frozen server-generated rules.
        self.config.pop('minimum_completed_missions_before_final_unlock', None)
        self.config['grid_two_start_positions'] = bool(self.grid_two_starts_var.get())
        self.config['unlock_all_rewards_after_final_grid_mission'] = bool(
            self.unlock_all_grid_rewards_var.get()
        )
        self.config['restrict_final_mission_rewards'] = bool(
            self.restrict_final_mission_rewards_var.get()
        )
        self.config['rewards_per_objective'] = rewards_per_check
        self.config['rewards_on_victory_only'] = bool(
            self.rewards_on_victory_only_var.get()
        )
        self.config['use_act_based_reward_multipliers'] = bool(
            self.use_act_reward_multipliers_var.get()
        )
        self.config['difficulty'] = self.difficulty_var.get()
        self.config['game_speed'] = self.game_speed_var.get()
        self.config['player_color'] = self.player_color_var.get()
        self.config['rainbowizer'] = bool(self.rainbowizer_var.get())
        self.config['eva_voice'] = self.eva_voice_var.get()
        reward_settings = self.current_reward_settings()
        self.config.setdefault('generation', {})['starting_unlocked_missions'] = STARTING_UNLOCKED_MISSIONS
        self.config['generation']['include_challenge_missions'] = bool(
            self.include_challenge_missions_var.get()
        )
        self.config['generation']['include_no_build_missions'] = bool(
            self.include_no_build_missions_var.get()
        )
        self.config['generation']['include_no_build_production_missions'] = bool(
            self.include_no_build_production_missions_var.get()
        )
        self.config['generation']['include_operation_missions'] = bool(
            self.include_operation_missions_var.get()
        )
        self.config['generation']['prioritize_no_build_missions'] = bool(
            self.prioritize_no_build_missions_var.get()
        )
        self.config['generation']['excluded_mission_codes'] = sorted(self.excluded_mission_codes)
        self.config['generation']['excluded_coop_mission_codes'] = sorted(
            self.excluded_coop_mission_codes
        )
        self.config['generation']['excluded_challenge_mission_codes'] = sorted(
            self.excluded_challenge_mission_codes
        )
        self.config['generation']['excluded_unit_access_ids'] = sorted(
            self.excluded_unit_access_ids
        )
        self.config['generation']['excluded_superweapon_ids'] = sorted(
            self.excluded_superweapon_ids
        )
        self.config['generation']['excluded_unit_buff_types'] = {
            unit_id: sorted(buff_types)
            for unit_id, buff_types in sorted(self.excluded_unit_buff_types.items())
            if buff_types
        }
        self.config['generation']['excluded_power_buff_types'] = {
            power_id: sorted(buff_types)
            for power_id, buff_types in sorted(
                self.excluded_power_buff_types.items()
            )
            if buff_types
        }
        self.config['generation']['buff_allied_helpers'] = bool(self.buff_allied_helpers_var.get())
        if self.selected_mission_category() != 'challenge':
            self.config['generation']['failure_assistance'] = reward_settings['failure_assistance']
        self.config['generation'].pop('experimental_player_unit_clones', None)
        self.config['generation']['enabled_reward_types'] = reward_settings['enabled_reward_types']
        self.config['generation']['randomize_unit_access'] = reward_settings['randomize_unit_access']
        self.config['generation']['access_limits'] = reward_settings['access_limits']
        starters = self.config.setdefault(
            'challenge_starters' if self.selected_mission_category() == 'challenge'
            else 'generation', {}
        )
        for key in ('start_with_tier_one_units', 'start_with_tier_one_defenses'):
            starters[key] = reward_settings[key]
        self.config['generation']['starting_reward_count'] = reward_settings['starting_reward_count']
        self.config['generation']['starting_reward_types'] = reward_settings['starting_reward_types']
        self.config['generation']['starting_unlock_rewards'] = reward_settings['starting_unlock_rewards']
        self.config['generation']['include_defensive_buildings'] = reward_settings['include_defensive_buildings']
        self.config['generation']['include_special_buildings'] = reward_settings['include_special_buildings']
        self.config['generation']['include_special_rewards'] = reward_settings['include_special_rewards']
        self.config['generation']['unlimited_hero_units'] = reward_settings['unlimited_hero_units']
        self.config['generation']['unlimited_buildings'] = reward_settings['unlimited_buildings']
        self.config['generation']['share_chaos_role_buffs'] = reward_settings['share_chaos_role_buffs']
        self.config['generation']['include_buff_rewards'] = reward_settings['include_buff_rewards']
        self.config['generation']['include_superweapon_rewards'] = reward_settings['include_superweapon_rewards']
        self.config['generation']['include_secondary_superweapon_rewards'] = reward_settings['include_secondary_superweapon_rewards']
        self.config['generation']['include_aid_power_rewards'] = reward_settings['include_aid_power_rewards']
        self.config['generation']['include_power_buff_rewards'] = reward_settings['include_power_buff_rewards']
        self.config['generation']['enabled_buff_types'] = reward_settings['enabled_buff_types']
        self.config['generation']['enabled_power_buff_types'] = reward_settings['enabled_power_buff_types']
        self.config['generation']['reward_weights'] = reward_settings['reward_weights']
        self.config['generation']['enemy_scaling'] = reward_settings['enemy_scaling']
        self.config['generation']['arsenal'] = reward_settings['arsenal']
        self.config['generation']['reward_mode'] = self.reward_mode_var.get()
        self.config['generation'].pop('close_game_on_victory', None)
        self.config.setdefault('archipelago', {}).setdefault('enabled', False)
        self.config['archipelago'].setdefault('slot_name', self.config.get('player_name', 'Commander'))
        save_config(self.config)

    def save_current_launcher_config(self):
        self.save_launcher_config(
            self.seed_var.get(),
            self.selected_mission_goal(),
            self.selected_rewards_per_check(),
        )
        return True

    def save_settings_file(self):
        """Export every launcher option without active seed progress."""
        if self.gameplay_settings_locked():
            return
        path = filedialog.asksaveasfilename(
            parent=self,
            title='Save Randomizer Settings',
            defaultextension='.json',
            initialfile='Mental Omega Randomizer Settings.json',
            filetypes=(
                ('Randomizer settings', '*.json'),
                ('Archipelago player settings', ('*.yaml', '*.yml')),
                ('All files', '*.*'),
            ),
        )
        if not path:
            return
        try:
            settings = self.settings_for_export()
            if Path(path).suffix.lower() in {'.yaml', '.yml'}:
                from Archipelago.yaml_config import serialize_player_yaml
                from randomizer.core.storage import atomic_write_text

                if self.selected_mission_category() == 'challenge':
                    raise ValueError('Save challenge settings as JSON.')
                slot = self.archipelago_slot_var.get().strip() or 'Commander'
                atomic_write_text(Path(path), serialize_player_yaml(settings, slot))
            else:
                write_portable_settings(path, settings)
        except Exception as exc:
            log_event(
                'portable_settings_save_failed',
                level=logging.ERROR,
                path=str(path),
                traceback=traceback.format_exc(),
            )
            messagebox.showerror(
                'Save Settings Failed',
                f'Could not save settings.\n\n{exc}',
                parent=self,
            )
            return
        self.append_log(f'Saved portable settings: {path}')
        messagebox.showinfo(
            'Settings Saved',
            'Settings saved. Share this file to reuse the selected mission pool.',
            parent=self,
        )

    def load_settings_file(self):
        """Import every launcher option while preserving run progress."""
        if self.challenge_launch_active():
            messagebox.showinfo('Challenges', 'Close the current challenge before loading settings.')
            return
        if self.gameplay_settings_locked() or getattr(self, '_coop_lobby', None):
            return
        path = filedialog.askopenfilename(
            parent=self,
            title='Load Randomizer Settings',
            filetypes=(
                ('Randomizer settings', '*.json'),
                ('Archipelago player settings', ('*.yaml', '*.yml')),
                ('All files', '*.*'),
            ),
        )
        if not path:
            return
        try:
            if Path(path).suffix.lower() in {'.yaml', '.yml'}:
                from Archipelago.yaml_config import parse_player_yaml

                player = parse_player_yaml(Path(path).read_text(encoding='utf-8-sig'))
                self._apply_archipelago_launcher_settings(player['launcher_settings'])
            else:
                self.apply_portable_settings(read_portable_settings(path))
        except Exception as exc:
            log_event(
                'portable_settings_load_failed',
                level=logging.ERROR,
                path=str(path),
                traceback=traceback.format_exc(),
            )
            messagebox.showerror(
                'Load Settings Failed',
                f'Could not load settings.\n\n{exc}',
                parent=self,
            )
            return
        self.append_log(f'Loaded portable settings: {path}')
        messagebox.showinfo(
            'Settings Loaded',
            'Settings loaded. Mission visibility applies immediately. '
            'Seed generation settings apply to the next seed.',
            parent=self,
        )

    def apply_portable_settings(self, config):
        """Apply one validated portable config to every live setting control."""
        if self.challenge_launch_active():
            return
        previous_setup = self.selected_mission_setup()
        config.pop('coop_feature_enabled', None)
        if not feature.COOP_FEATURE_ENABLED:
            config['coop_mode'] = False
        generation = config.setdefault('generation', {})
        normalize_mission_exclusions(generation)
        for key in MISSION_EXCLUSION_KEYS:
            setattr(self, key, set(generation[key]))
        self.config = config
        category = config.get('mission_category') or (
            'coop' if config.get('coop_mode') else 'campaign'
        )
        self.mission_category_var.set(category)
        self.challenge_player_count_var.set(str(config.get('challenge_player_count', 1)))
        self.challenge_country_var.set(str(config.get('challenge_country') or 'UnitedStates'))
        self.restore_challenge_local_options_from_config()
        self.coop_mode_var.set(bool(config.get('coop_mode', False)))
        self.sync_mission_transport_mode()
        if generation.get('reward_mode') == 'Chaos (Experimental)':
            generation['reward_mode'] = 'Chaos'
        reward_settings = self.config_reward_settings()
        generation['starting_unlock_rewards'] = reward_settings['starting_unlock_rewards']
        self.dark_mode_var.set(bool(self.config.get('dark_mode', False)))
        self.hide_reward_details_var.set(bool(
            self.config.get('hide_reward_details', False)
        ))
        self.hide_locked_grid_missions_var.set(bool(
            self.config.get('hide_locked_grid_missions', False)
        ))
        self.seed_var.set(str(self.config.get('seed', '')))
        self.campaign_var.set(valid_choice(
            self.config.get('campaign_filter'),
            CAMPAIGN_FILTERS,
            CAMPAIGN_FILTERS[0],
        ))
        self.mission_goal_var.set(max(
            1, int(self.config.get('mission_goal', DEFAULT_MISSION_GOAL))
        ))
        self.progression_mode_var.set(valid_choice(
            self.config.get('progression_mode'),
            PROGRESSION_MODES,
            PROGRESSION_MODES[0],
        ))
        self.required_victory_missions_var.set(str(self.config.get('required_victory_missions', 1)))
        self.mission_unlock_mode_var.set(self.config.get('mission_unlock_mode', 'Standard'))
        self.grid_two_starts_var.set(bool(
            self.config.get('grid_two_start_positions', False)
        ))
        self.unlock_all_grid_rewards_var.set(bool(
            self.config.get('unlock_all_rewards_after_final_grid_mission', False)
        ))
        self.restrict_final_mission_rewards_var.set(bool(
            self.config.get('restrict_final_mission_rewards', True)
        ))
        self.rewards_per_check_var.set(max(1, min(
            MAX_REWARDS_PER_CHECK,
            int(self.config.get(
                'rewards_per_objective', DEFAULT_REWARDS_PER_CHECK
            )),
        )))
        self.rewards_on_victory_only_var.set(bool(
            self.config.get('rewards_on_victory_only', False)
        ))
        self.use_act_reward_multipliers_var.set(bool(
            self.config.get('use_act_based_reward_multipliers', True)
        ))
        self.difficulty_var.set(valid_choice(
            self.config.get('difficulty'),
            [name for name, _ in DIFFICULTIES],
            DIFFICULTIES[0][0],
        ))
        self.game_speed_var.set(valid_choice(
            self.config.get('game_speed'),
            [name for name, _ in GAME_SPEEDS],
            GAME_SPEEDS[0][0],
        ))
        self.player_color_var.set(valid_choice(
            self.config.get('player_color'),
            PLAYER_COLORS,
            PLAYER_COLORS[0],
        ))
        self.rainbowizer_var.set(bool(
            self.config.get('rainbowizer', False)
        ))
        self.eva_voice_var.set(valid_choice(
            self.config.get('eva_voice'),
            EVA_VOICE_CHOICES,
            EVA_VOICE_CHOICES[0],
        ))

        self.include_challenge_missions_var.set(bool(
            generation.get('include_challenge_missions', False)
        ))
        self.include_no_build_missions_var.set(bool(
            generation.get('include_no_build_missions', True)
        ))
        self.include_no_build_production_missions_var.set(bool(
            generation.get('include_no_build_production_missions', True)
        ))
        self.include_operation_missions_var.set(bool(
            generation.get('include_operation_missions', True)
        ))
        self.prioritize_no_build_missions_var.set(bool(
            generation.get('prioritize_no_build_missions', False)
        ))
        self.reward_mode_var.set(valid_choice(
            generation.get('reward_mode'),
            REWARD_MODES,
            REWARD_MODES[0],
        ))
        self.limit_access_rewards_var.set(
            reward_settings['access_limits']['enabled']
        )
        self.unit_access_limit_var.set(
            reward_settings['access_limits']['units']
        )
        self.power_access_limit_var.set(
            reward_settings['access_limits']['powers']
        )

        self.excluded_unit_access_ids = {
            str(unit_id).upper()
            for unit_id in reward_settings['excluded_unit_access_ids']
        }
        self.excluded_superweapon_ids = {
            str(power_id).upper()
            for power_id in reward_settings['excluded_superweapon_ids']
        }
        self.excluded_unit_buff_types = {
            str(unit_id).upper(): set(buff_types)
            for unit_id, buff_types in reward_settings[
                'excluded_unit_buff_types'
            ].items()
        }
        self.excluded_power_buff_types = {
            str(power_id).upper(): set(buff_types)
            for power_id, buff_types in reward_settings[
                'excluded_power_buff_types'
            ].items()
        }
        arsenal_settings = reward_settings['arsenal']
        enabled_arsenal_factions = set(arsenal_settings['factions'])
        for faction in ARSENAL_FACTIONS:
            self.arsenal_faction_vars[faction].set(
                faction in enabled_arsenal_factions
            )
        for tier in ARSENAL_TIERS:
            for unit_type in ARSENAL_UNIT_TYPES:
                self.arsenal_roster_size_vars[tier][unit_type].set(
                    arsenal_settings['roster_sizes'][tier][unit_type]
                )
        for power_type in ARSENAL_POWER_TYPES:
            self.arsenal_power_count_vars[power_type].set(
                arsenal_settings['power_counts'][power_type]
            )

        setting_vars = {
            'randomize_unit_access': self.randomize_unit_access_var,
            'start_with_tier_one_units': self.start_with_tier_one_units_var,
            'start_with_tier_one_defenses': self.start_with_tier_one_defenses_var,
            'include_defensive_buildings': self.include_defensive_buildings_var,
            'include_special_buildings': self.include_special_buildings_var,
            'include_special_rewards': self.include_special_rewards_var,
            'unlimited_hero_units': self.unlimited_hero_units_var,
            'unlimited_buildings': self.unlimited_buildings_var,
            'share_chaos_role_buffs': self.share_chaos_role_buffs_var,
            'buff_allied_helpers': self.buff_allied_helpers_var,
            'failure_assistance': self.failure_assistance_var,
            'include_buff_rewards': self.include_buff_rewards_var,
            'include_superweapon_rewards': self.include_superweapon_rewards_var,
            'include_secondary_superweapon_rewards': (
                self.include_secondary_superweapon_rewards_var
            ),
            'include_aid_power_rewards': self.include_aid_power_rewards_var,
            'include_power_buff_rewards': self.include_power_buff_rewards_var,
        }
        for key, variable in setting_vars.items():
            variable.set(bool(reward_settings[key]))
        self.failure_assistance_var.set(bool(generation.get('failure_assistance', False)))
        self._starter_settings_category = category
        self.starting_reward_count_var.set(str(reward_settings['starting_reward_count']))
        allowed_starting_types = set(reward_settings['starting_reward_types'])
        for definition in STARTING_REWARD_TYPE_DEFINITIONS:
            self.starting_reward_type_vars[definition['id']].set(
                definition['id'] in allowed_starting_types
            )
        self.manual_starting_reward_names = set(reward_settings['starting_unlock_rewards'])

        enemy_settings = reward_settings['enemy_scaling']
        self.enemy_maximum_total_buffs_var.set(
            enemy_settings['maximum_total_buffs']
        )
        allowed_enemy = set(enemy_settings['allowed_buff_ids'])
        for definition in ENEMY_BUFF_DEFINITIONS:
            effect_id = definition['id']
            self.enemy_buff_enabled_vars[effect_id].set(
                effect_id in allowed_enemy
            )
            self.enemy_buff_cap_vars[effect_id].set(
                enemy_settings['caps'][effect_id]
            )
        self.sync_enemy_buff_group_vars()

        enabled_unit_buffs = set(reward_settings['enabled_buff_types'])
        for buff_type in BUFF_TYPES:
            self.buff_type_vars[buff_type['id']].set(
                buff_type['id'] in enabled_unit_buffs
            )
        enabled_power_buffs = set(
            reward_settings['enabled_power_buff_types']
        )
        for buff_type in POWER_BUFF_TYPES:
            self.power_buff_type_vars[buff_type['id']].set(
                buff_type['id'] in enabled_power_buffs
            )

        weights = reward_settings['reward_weights']
        for definition in MAIN_REWARD_WEIGHT_TYPES:
            weight_id = definition['id']
            self.main_reward_weight_vars[weight_id].set(
                weights['main'][weight_id]
            )
        for weight_id, _label in UNIT_BUFF_WEIGHT_TYPES:
            self.unit_buff_weight_vars[weight_id].set(
                weights['unit_buffs'][weight_id]
            )
        for weight_id, _label in POWER_BUFF_WEIGHT_TYPES:
            self.power_buff_weight_vars[weight_id].set(
                weights['power_buffs'][weight_id]
            )

        save_config(self.config)
        self.apply_color_mode()
        self.refresh_setting_states()
        self.refresh_rewards_per_check_message()
        self.update_mission_goal_limit()
        self.refresh_advanced_pool_views()
        self.grid_render_signature = None
        self.unlock_dashboard_signature = None
        self.refresh_grid_mission_visibility()
        self.refresh_progress_view()
        self.refresh_coop_controls()
        if previous_setup != self.selected_mission_setup():
            if self.archipelago_run_active():
                # Signed server state already selected the pool. Switching
                # presentation must not reload a standalone save over it.
                self.refresh_missions()
            else:
                self.on_coop_mode_changed()
