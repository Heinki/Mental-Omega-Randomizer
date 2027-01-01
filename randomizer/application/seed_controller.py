"""Deterministic seed creation and mission-check completion."""

from time import monotonic

from randomizer.progression.grid import required_goals
from randomizer.ui.grid_victory import schedule_grid_victory

from ._dependencies import (
    ARSENAL_MODE,
    CAMPAIGN_FILTERS,
    CHECK_SCHEMA_VERSION,
    CONFIG_PATH,
    DEFAULT_MISSION_GOAL,
    DEFAULT_REWARDS_PER_CHECK,
    ENEMY_REWARD_PLAN_VERSION,
    LATE_FOEHN_MISSION_CODES,
    LOW_LEVEL_MISSION_COUNT,
    MAX_REWARDS_PER_CHECK,
    NO_BUILD_MISSION_CODES,
    REWARD_POOL,
    REWARDS_PER_CHECK_MAXIMUM_MESSAGE,
    REWARDS_PER_CHECK_MESSAGE_THRESHOLDS,
    STARTING_UNLOCKED_MISSIONS,
    campaign_mission_counts,
    check_rewards,
    classic_mission_order,
    create_grid,
    filter_missions_by_build_settings,
    generate_mission_arsenals,
    grid_opening_mission_count,
    log_event,
    messagebox,
    normalize_faction,
    now_stamp,
    plan_enemy_check_rewards,
    random,
    reward_names,
    seed_campaign_limits,
    seed_mission_order,
    tk,
    tier_one_role_label,
    unit_display_label,
)

from randomizer.generation.seed_controller import SeedGeneration
from randomizer.challenges.presentation import challenge_color_group

class SeedController(SeedGeneration):

    def on_new_seed(self):
        if self.challenge_launch_active():
            messagebox.showinfo('Challenges', 'Close the active challenge before starting a new seed.')
            return
        if self.gameplay_settings_locked():
            return
        if self.coop_guest_connected():
            messagebox.showinfo('Co-op', 'Only host can generate a shared seed.')
            return
        if self.state and self.state.get('completed_missions'):
            confirmed = messagebox.askyesno(
                'Start New Seed',
                'This will replace the current randomizer progress. Start a new seed?',
            )
            if not confirmed:
                return

        self.generate_seed_from_settings()

    def generate_seed_from_settings(self):
        if self.challenge_launch_active():
            return
        if self.gameplay_settings_locked():
            return
        options = self.seed_generation_options_from_settings()
        if options is None:
            return
        self.run_in_background(
            'Generating new randomizer run...',
            'Building mission order and reward plan. Large reward pools can take a while.',
            lambda: self.build_seed_generation(options),
            self.finish_seed_generation,
            self.handle_seed_generation_error,
        )

    def seed_generation_options_from_settings(self):
        """Validate live controls and freeze one exact generation request."""
        if self.gameplay_settings_locked():
            return None
        category = self.selected_mission_category()
        if category == 'challenge' and self.progression_mode_var.get() == 'Shop Mode':
            self.append_log('Challenges support Classic, Grid Mode and Mission List.', error=True)
            return None
        if not self.missions:
            cause = getattr(self, '_mission_load_error', '')
            self.append_log(
                f'Cannot generate seed: mission loading failed: {cause}' if cause
                else 'Cannot generate seed: no missions loaded. Check the Launcher Log.',
                error=True,
            )
            return

        seed_missions = self.filtered_missions_for_seed()
        if not seed_missions:
            self.append_log(f'Cannot generate seed: no missions match {self.campaign_var.get()}.', error=True)
            return

        self.clear_log()
        requested_seed = self.seed_var.get().strip()
        seed = requested_seed or f'MO-{random.randrange(0x10000000):08X}'
        mission_goal = (
            len(seed_missions)
            if self.progression_mode_var.get() == 'Shop Mode'
            else self.selected_mission_goal()
        )
        rewards_per_check = self.selected_rewards_per_check()
        rewards_on_victory_only = bool(
            self.rewards_on_victory_only_var.get()
        )
        use_act_based_reward_multipliers = bool(
            self.use_act_reward_multipliers_var.get()
        )
        unlock_all_grid_rewards = bool(self.unlock_all_grid_rewards_var.get())
        reward_settings = self.current_reward_settings()
        arsenal_mode = self.reward_mode_var.get() == ARSENAL_MODE
        if arsenal_mode:
            reward_settings = dict(reward_settings)
            reward_settings.update({
                'randomize_unit_access': True,
                'start_with_tier_one_units': False,
                'start_with_tier_one_defenses': False,
                'starting_reward_count': 0,
                'starting_unlock_rewards': [],
            })
            arsenal_settings = reward_settings['arsenal']
            if not arsenal_settings['factions']:
                self.append_log(
                    'Cannot generate seed: Randomizer Arsenal needs at least one faction.',
                    error=True,
                )
                return
            if not any(
                count
                for tier in arsenal_settings['roster_sizes'].values()
                for count in tier.values()
            ) and not any(arsenal_settings['power_counts'].values()):
                self.append_log(
                    'Cannot generate seed: Randomizer Arsenal roster sizes are all zero.',
                    error=True,
                )
                return
            if not (
                reward_settings['include_buff_rewards']
                or reward_settings['include_power_buff_rewards']
            ):
                self.append_log(
                    'Cannot generate seed: Randomizer Arsenal rewards must enable unit or power buffs.',
                    error=True,
                )
                return
        power_sources_enabled = any((
            reward_settings['include_superweapon_rewards'],
            reward_settings['include_secondary_superweapon_rewards'],
            reward_settings['include_aid_power_rewards'],
        ))
        if not any((
            reward_settings['randomize_unit_access'],
            reward_settings['include_buff_rewards'],
            reward_settings['include_superweapon_rewards'],
            reward_settings['include_secondary_superweapon_rewards'],
            reward_settings['include_aid_power_rewards'],
            (
                reward_settings['include_power_buff_rewards']
                and power_sources_enabled
            ),
        )):
            self.append_log('Cannot generate seed: enable at least one reward-pool option.', error=True)
            return
        if reward_settings['include_buff_rewards'] and not reward_settings['enabled_buff_types']:
            self.append_log('Cannot generate seed: buff rewards are enabled but no buff types are selected.', error=True)
            return
        if (
            reward_settings['include_power_buff_rewards']
            and power_sources_enabled
            and not reward_settings['enabled_power_buff_types']
        ):
            self.append_log(
                'Cannot generate seed: power buffs are enabled but no power buff types are selected.',
                error=True,
            )
            return
        if not any(
            reward_settings['reward_weights']['main'].values()
        ):
            self.append_log(
                'Cannot generate seed: enable at least one main reward weight.',
                error=True,
            )
            return
        if (
            reward_settings['starting_reward_count'] > 0
            and not reward_settings['starting_reward_types']
        ):
            self.append_log(
                'Cannot generate seed: Starting Rewards has no allowed reward types.',
                error=True,
            )
            return

        generation_context = {
            'mission_category': category,
            'campaign_filter': self.campaign_var.get(),
            'reward_mode': self.reward_mode_var.get(),
            'restrict_final_mission_rewards': bool(self.restrict_final_mission_rewards_var.get()),
            'use_act_based_reward_multipliers': (
                use_act_based_reward_multipliers
            ),
        }
        self._seed_generation_context = generation_context
        self._reward_settings_override = reward_settings
        starting_unit_ids = self.starting_tier_one_unit_ids_for_seed(seed, reward_settings)
        starting_defense_ids = self.starting_tier_one_defense_ids_for_seed(
            reward_settings,
            seed=seed,
        )
        self._starting_unit_ids_override = starting_unit_ids
        self._starting_defense_ids_override = starting_defense_ids
        return {
            **generation_context,
            'seed': seed,
            'seed_was_explicit': bool(requested_seed),
            'seed_missions': list(seed_missions),
            'mission_goal': mission_goal,
            'rewards_per_check': rewards_per_check,
            'rewards_on_victory_only': rewards_on_victory_only,
            'use_act_based_reward_multipliers': (
                use_act_based_reward_multipliers
            ),
            'unlock_all_grid_rewards': unlock_all_grid_rewards,
            'reward_settings': reward_settings,
            'starting_defense_ids': starting_defense_ids,
            'starting_unit_ids': starting_unit_ids,
            'progression_mode': self.progression_mode_var.get(),
            'coop_mode': bool(self.coop_mode_var.get()),
            'mission_category': category,
            'challenge_player_count': int(self.challenge_player_count_var.get()),
            'two_start_positions': bool(self.grid_two_starts_var.get()),
            'required_victory_missions': self.required_victory_missions_var.get(),
            'mission_pool_settings': {
                'include_skirmishes': bool(self.include_skirmishes_var.get()),
                'include_challenge_missions': self.optional_challenges_enabled(),
                'include_no_build_missions': bool(self.include_no_build_missions_var.get()),
                'include_no_build_production_missions': bool(
                    self.include_no_build_production_missions_var.get()
                ),
                'include_operation_missions': bool(
                    self.include_operation_missions_var.get()
                ),
                'prioritize_no_build_missions': bool(
                    self.prioritize_no_build_missions_var.get()
                ),
            },
            '_progress': self.queue_busy_progress,
        }

    def clear_seed_generation_overrides(self):
        self._reward_settings_override = None
        self._starting_defense_ids_override = None
        self._starting_unit_ids_override = None
        self._arsenal_override = None
        self._seed_generation_context = None

    def finish_seed_generation(self, result):
        self.state = result['state']
        self.clear_seed_generation_overrides()
        seed = result['seed']
        mission_goal = result['mission_goal']
        rewards_per_check = result['rewards_per_check']
        rewards_on_victory_only = result['rewards_on_victory_only']
        use_act_based_reward_multipliers = result[
            'use_act_based_reward_multipliers'
        ]
        starting_defense_ids = result['starting_defense_ids']
        starting_unit_ids = result['starting_unit_ids']
        starting_rewards = result['starting_rewards']
        manual_starting_rewards = result['manual_starting_rewards']
        random_starting_rewards = result['random_starting_rewards']
        campaign_counts = result['campaign_counts']
        campaign_limits = result['campaign_limits']
        progression_mode = result['progression_mode']
        grid = result['grid']
        # Keep an explicitly requested seed visible for intentional replay;
        # leave the input blank after an automatic seed so the next run is
        # actually new.
        if not result.get('seed_was_explicit', False):
            self.seed_var.set('')
        self.reset_archipelago_after_new_seed()
        self.save_state()
        self.save_launcher_config(seed, mission_goal, rewards_per_check)
        self.disable_generated_rules_for_client()
        self.redraw_mission_tree()
        self.update_header_summary()
        self.refresh_progress_view()
        opening = (
            'Start from the top-left neighbors.'
            if grid is not None and grid.get('two_start_positions')
            else 'Start from the top-left node.'
            if grid is not None
            else 'First campaign mission is open.'
            if progression_mode == 'Classic'
            else f'First {self.state["starting_unlocked_missions"]} missions are open.'
        )
        self.append_log(
            f'Generated seed {seed}. Finish {mission_goal} missions. '
            f'{rewards_per_check} reward(s) per '
            f'{"mission" if rewards_on_victory_only else "objective"}'
            f'{", multiplied by mission weight" if use_act_based_reward_multipliers else ""}. '
            f'{opening} '
            f'Setup saved to {CONFIG_PATH}.'
        )
        if starting_unit_ids:
            self.append_log(
                'Starting Tier 1 units: '
                + ', '.join(
                    tier_one_role_label(unit_id) or unit_display_label(unit_id)
                    for unit_id in starting_unit_ids
                )
                + '.'
            )
        if starting_defense_ids:
            self.append_log(
                'Starting Tier 1 defenses: '
                + ', '.join(
                    self.display_starting_tier_one_defense_labels()
                )
                + '.'
            )
        if manual_starting_rewards:
            self.append_log(
                'Starting unlocks: ' + reward_names(manual_starting_rewards)
            )
        if random_starting_rewards:
            self.append_log(
                'Random starting rewards: ' + reward_names(random_starting_rewards)
            )
        if campaign_counts.get('Foehn') and len(campaign_counts) > 1:
            if progression_mode == 'Classic':
                self.append_log(
                    f'Classic catalogue prefix includes {campaign_limits.get("Foehn", 0)} '
                    'Foehn mission(s).'
                )
            else:
                self.append_log(
                    f'Foehn pool: {campaign_counts["Foehn"]} missions available; '
                    f'this seed is limited to {campaign_limits["Foehn"]} Foehn mission(s).'
                )
        log_event(
            'seed_generated',
            seed=seed,
            campaign=result['campaign_filter'],
            reward_mode=result['reward_mode'],
            progression_mode=progression_mode,
            grid=grid,
            mission_goal=mission_goal,
            rewards_per_check=rewards_per_check,
            mission_order=result['mission_codes'],
            campaign_mission_counts=campaign_counts,
            campaign_mission_limits=campaign_limits,
            reward_settings=result['reward_settings'],
            ai_enemy_reward_limit=result['reward_settings'][
                'enemy_scaling'
            ]['maximum_total_buffs'],
            standalone_enemy_rewards=len(
                self.state.get('enemy_reward_plan', ())
            ),
            starting_defense_ids=starting_defense_ids,
            starting_unit_ids=starting_unit_ids,
            starting_rewards=[reward.get('name') for reward in starting_rewards],
            manual_starting_rewards=[
                reward.get('name') for reward in manual_starting_rewards
            ],
        )

    def handle_seed_generation_error(self, exc, detail):
        self.clear_seed_generation_overrides()
        message = str(exc) or 'Seed generation failed.'
        self.append_log(message, error=True)
        if isinstance(exc, ValueError):
            messagebox.showwarning('Cannot Generate Seed', message)
            return
        self.append_log(detail, error=True)
        messagebox.showerror('Generation Failed', 'Seed generation failed. See log for details.')

    def unlock_mission_check(self, code, check_id, source, *, started_at=None):
        if not self.state:
            return False

        checks = self.mission_checks(code)
        target = next((check for check in checks if check.get('id') == check_id), None)
        if target is None:
            return False
        if target.get('unlocked'):
            return False

        earned_now = []
        grid = self.state.get('grid', {})
        grid_goal_victory = (
            check_id == 'victory'
            and self.active_progression_mode() == 'Grid Mode'
            and set(required_goals(grid)).difference(
                self.state.get('completed_missions', [])
            ) == {code}
        )
        grid_unlocks = self.mission_unlocks(code) if check_id == 'victory' else []
        released_rewards = []
        released_checks = []
        previously_released_rewards = []
        archipelago_active = self.archipelago_run_active()
        newly_earned_enemy_checks = []
        if check_id == 'victory':
            completed = self.state.setdefault('completed_missions', [])
            if code not in completed:
                completed.append(code)
                if started_at is not None and self.active_progression_mode() == 'Grid Mode':
                    self.state.setdefault('grid_mission_times', {})[code] = int(
                        monotonic() - started_at
                    )
            cleared_assistance = self.state.setdefault('mission_failure_stacks', {}).pop(code, 0)
            self.state.setdefault('mission_assistance_units', {}).pop(code, None)
            for check in checks:
                if not check.get('unlocked'):
                    was_released = bool(check.pop('released', False))
                    check['unlocked'] = True
                    if was_released and not archipelago_active:
                        previously_released_rewards.extend(check_rewards(check))
                    elif not archipelago_active:
                        earned_now.extend(check_rewards(check))
                        newly_earned_enemy_checks.append(check)
        else:
            cleared_assistance = 0
            was_released = bool(target.pop('released', False))
            target['unlocked'] = True
            if was_released and not archipelago_active:
                previously_released_rewards.extend(check_rewards(target))
            elif not archipelago_active:
                earned_now.extend(check_rewards(target))
                newly_earned_enemy_checks.append(target)

        self.sync_grid_progression()
        if (
            grid_goal_victory
            and not archipelago_active
            and self.state.get('unlock_all_rewards_after_final_grid_mission', False)
        ):
            released_rewards, released_checks = self.release_remaining_grid_rewards()
        enemy_earned_now = [
            reward
            for check in newly_earned_enemy_checks
            for reward in self.enemy_rewards_for_check(
                code, str(check.get('id', ''))
            )
        ]
        enemy_earned_now.extend(
            reward
            for released_code, released_check_id in released_checks
            for reward in self.enemy_rewards_for_check(
                released_code, released_check_id
            )
        )
        if enemy_earned_now:
            self._enemy_buffs_view_dirty = True
        self.state['earned_rewards'] = self.earned_rewards_from_checks()
        self.save_state()
        archipelago_reported_locations = ()
        if check_id == 'victory':
            archipelago_reported_locations = (
                self.report_archipelago_mission_completion(code)
            )
        else:
            self.report_archipelago_objective_check(code, check_id)
        reward_note = (
            'Archipelago check reported; rewards arrive from server.'
            if archipelago_active
            else f'Reward(s) earned: {reward_names(earned_now)}'
            if earned_now
            else f'{len(previously_released_rewards)} assigned reward(s) were already released at Grid victory.'
            if previously_released_rewards
            else 'No reward assigned.'
        )
        self.append_log(
            f'{source}: {code} {target.get("name", check_id)} complete. '
            + reward_note
        )
        if enemy_earned_now:
            self.append_log(
                'Additional enemy bonus(es) acquired: '
                + ', '.join(
                    self.enemy_reward_text(reward)
                    for reward in enemy_earned_now
                )
            )
        reward_summary = self.mission_reward_summary(code)
        if check_id == 'victory':
            multiplier_note = (
                'Mission Reward Multiplier: '
                f'x{reward_summary["multiplier"]}. '
                if self.act_reward_multipliers_enabled()
                else ''
            )
            final_note = (
                multiplier_note
                +
                f'Base rewards: {reward_summary["base_rewards"]}. '
                f'Final rewards: {reward_summary["final_rewards"]}.'
            )
            if reward_summary['max_rewards_achieved']:
                final_note += ' Max rewards achieved.'
            self.append_log(final_note)
        log_event(
            'mission_check_unlocked',
            seed=self.state.get('seed', ''),
            code=code,
            check_id=check_id,
            check_name=target.get('name', check_id),
            source=source,
            rewards=[reward.get('name') for reward in earned_now],
            enemy_rewards=[
                reward.get('name') for reward in enemy_earned_now
            ],
            previously_released_rewards=len(previously_released_rewards),
            reward_multiplier=reward_summary['multiplier'],
            base_rewards=reward_summary['base_rewards'],
            final_rewards=reward_summary['final_rewards'],
            archipelago=(
                self._archipelago_log_context(
                    self.mission_lookup().get(code, {})
                )
                if archipelago_active
                else None
            ),
        )
        if check_id == 'victory' and len(earned_now) > len(check_rewards(target)):
            self.append_log('Victory granted any missed objective rewards for this mission.')
        if cleared_assistance:
            self.append_log(
                f'Mission victory removed {cleared_assistance} retry assistance stack(s) from {code}.'
            )
        if grid_goal_victory:
            names = [self.mission_lookup().get(item, {}).get('title', item) for item in grid_unlocks]
            unlock_note = (
                f' Newly unlocked: {", ".join(names)}.'
                if names
                else ' No locked grid missions remained.'
            )
            if archipelago_active:
                release_note = (
                    ' Remaining Archipelago GRID locations were queued for '
                    'server confirmation '
                    f'({len(archipelago_reported_locations)} newly queued).'
                    if self.state.get(
                        'unlock_all_rewards_after_final_grid_mission', False
                    )
                    else ' Unchecked Archipelago locations remain pending.'
                )
                self.append_log(
                    f'All required Grid victories achieved: {code}. Randomizer victory achieved. '
                    'Required victory objectives are complete.'
                    f'{release_note}{unlock_note}'
                )
            else:
                reward_note = ' Rewards on unfinished missions remain pending.'
                if self.state.get('unlock_all_rewards_after_final_grid_mission', False):
                    released_items = (
                        'All pending seed rewards within the access limits'
                        if self.grid_uses_access_limits()
                        else 'All pending seed rewards and the complete configured arsenal'
                    )
                    reward_note = (
                        f' {released_items} are unlocked '
                        f'({len(released_rewards)} newly released rewards).'
                    )
                self.append_log(
                    f'All required Grid victories achieved: {code}. Randomizer victory achieved. '
                    f'All remaining grid missions are unlocked.{reward_note}{unlock_note}'
                )
            log_event(
                'randomizer_victory_achieved',
                seed=self.state.get('seed', ''),
                progression_mode='Grid Mode',
                goal_code=code,
                unlocked_missions=grid_unlocks,
                released_rewards=len(released_rewards),
                released_checks=len(released_checks),
                completed_missions=len(self.state.get('completed_missions', [])),
            )
        elif grid_unlocks:
            names = [self.mission_lookup().get(item, {}).get('title', item) for item in grid_unlocks]
            self.append_log(f'Grid neighbors unlocked: {", ".join(names)}.')
        if check_id == 'victory' and self.is_run_complete():
            if not grid_goal_victory:
                self.append_log('Randomizer goal complete.')
            log_event(
                'randomizer_goal_complete',
                seed=self.state.get('seed', ''),
                progression_mode=self.active_progression_mode(),
                completed_missions=len(self.state.get('completed_missions', [])),
            )
        self.redraw_mission_tree()
        self.refresh_progress_view()
        if grid_goal_victory:
            schedule_grid_victory(self)
        return True

    def on_debug_mark_complete(self):
        if self.coop_guest_connected():
            messagebox.showinfo('Co-op', 'Only host can complete shared co-op missions.')
            return
        process = getattr(self, 'active_game_process', None)
        if self.state.get('coop_mode') and process is not None and process.poll() is None:
            messagebox.showinfo('Co-op', 'Close the co-op game before recording victory.')
            return
        if not self.state:
            messagebox.showwarning('No Seed', 'Generate a seed before changing debug progress.')
            return

        mission = self.selected_mission()
        if mission is None:
            self.append_log('Debug completion failed: no valid mission selected.', error=True)
            return

        code = mission['code']
        if self.is_mission_complete(code):
            self.append_log(f'Debug completion skipped; mission is already complete: {code}')
            return

        victory = next(
            (check for check in self.mission_checks(code) if check.get('id') == 'victory'),
            None,
        )
        if victory is None:
            self.append_log(f'Debug completion failed; no victory check exists for {code}.', error=True)
            return

        if self.state.get('coop_mode') and not messagebox.askyesno(
            'Record Co-op Victory',
            f'Did both players win {mission.get("title", code)}? This advances the shared run.',
        ):
            return

        log_event(
            'debug_mission_completion_requested',
            seed=self.state.get('seed', ''),
            code=code,
            title=mission.get('title'),
            scenario=mission.get('scenario'),
        )
        if self.unlock_mission_check(code, victory['id'], 'Debug override'):
            self.disable_generated_rules_for_client()

    def filtered_missions_for_seed(self):
        missions = self.mission_pool_candidates()
        return filter_missions_by_build_settings(
            missions,
            include_true_no_build=self.include_no_build_missions_var.get(),
            include_no_build_production=(
                self.include_no_build_production_missions_var.get()
            ),
            include_operation_missions=self.include_operation_missions_var.get(),
        )

    def randomizer_order_map(self):
        order = self.state.get('mission_order', [])
        return {code: idx + 1 for idx, code in enumerate(order)}

    def visible_missions(self):
        if self.state:
            shown_codes = set(self.unlocked_mission_codes()) | set(self.state.get('completed_missions', []))
            visible = [(idx, mission) for idx, mission in enumerate(self.missions) if mission['code'] in shown_codes]
        else:
            eligible = {mission["code"] for mission in self.filtered_missions_for_seed()}
            visible = [(idx, mission) for idx, mission in enumerate(self.missions)
                       if mission["code"] in eligible]
        visible = [
            item for item in visible if self.mission_matches_search(item[1])
        ]
        order_map = self.randomizer_order_map()
        unlocked = set(self.unlocked_mission_codes())
        def default_sort_key(item):
            _, mission = item
            done = self.is_mission_complete(mission['code'])
            return (1 if done else 0, order_map.get(mission['code'], 9999))

        if not self.mission_sort_column:
            return sorted(visible, key=default_sort_key)

        column = self.mission_sort_column

        def selected_sort_key(item):
            idx, mission = item
            code = mission['code']
            checks_done, checks_total = self.mission_check_counts(code)
            if self.is_mission_complete(code):
                state = 'done'
            elif code in unlocked:
                state = 'open'
            elif self.state:
                state = 'locked'
            else:
                state = 'vanilla'
            values = {
                'order': order_map.get(code, idx + 1),
                'state': state,
                'checks': (
                    checks_done / checks_total if checks_total else -1,
                    checks_done,
                    checks_total,
                ),
                'faction': (challenge_color_group(mission)
                            or mission.get('side') or '').casefold(),
                'code': code.casefold(),
                'title': (mission.get('title') or code).casefold(),
            }
            return (values[column], order_map.get(code, idx + 1))

        return sorted(visible, key=selected_sort_key, reverse=self.mission_sort_reverse)

    def selected_mission_goal(self):
        try:
            goal = int(self.mission_goal_var.get())
        except (TypeError, ValueError, tk.TclError):
            goal = DEFAULT_MISSION_GOAL
        mission_count = len(self.filtered_missions_for_seed()) or len(self.missions)
        return max(1, min(goal, mission_count))

    def selected_rewards_per_check(self):
        try:
            value = int(self.rewards_per_check_var.get())
        except (TypeError, ValueError, tk.TclError):
            value = DEFAULT_REWARDS_PER_CHECK
        value = max(1, min(value, MAX_REWARDS_PER_CHECK))
        self.rewards_per_check_var.set(value)
        return value

    @staticmethod
    def validate_rewards_per_check(proposed_value):
        if proposed_value == '':
            return True
        if not proposed_value.isdigit():
            return False
        return 1 <= int(proposed_value) <= MAX_REWARDS_PER_CHECK

    @staticmethod
    def rewards_per_check_message(value):
        if value >= MAX_REWARDS_PER_CHECK:
            return REWARDS_PER_CHECK_MAXIMUM_MESSAGE
        for threshold, message in REWARDS_PER_CHECK_MESSAGE_THRESHOLDS:
            if value >= threshold:
                return message
        return ''

    def refresh_rewards_per_check_message(self, *_args):
        try:
            value = int(self.rewards_per_check_var.get())
        except (TypeError, ValueError, tk.TclError):
            value = 0

        victory_only = bool(self.rewards_on_victory_only_var.get())
        self.rewards_per_check_label.configure(
            text=(
                'Rewards per mission'
                if victory_only else 'Rewards per objective'
            )
        )
        message = self.rewards_per_check_message(value)

        self.rewards_per_check_message_label.configure(text=message)
        if message:
            self.rewards_per_check_message_label.grid()
        else:
            self.rewards_per_check_message_label.grid_remove()
