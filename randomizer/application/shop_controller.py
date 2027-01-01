"""Standalone Shop Mode UI coordination."""

from collections import Counter
from dataclasses import replace
import uuid
import tkinter as tk
from tkinter import messagebox
from randomizer.core.paths import DEBUG_LOG, GAME_ROOT

from ._dependencies import (
    BUFF_TARGETS,
    BUFF_TYPES,
    DIFFICULTIES,
    GAME_EXE,
    GAME_LAUNCHER_EXE,
    POWER_BUFF_TYPES,
    STANDARD_STARTER_FAMILIES_BY_CAMPAIGN,
    cameo_extraction_pending,
    custom_sidebar_preview,
    ensure_superweapon_cameos,
    ensure_unit_cameos,
    save_config,
)

from randomizer.rewards.definitions import unit_display_label
from randomizer.rewards.display import (
    buff_effect_lines, reward_display_name, unit_buff_counts, inherited_unit_buff_rewards,
)
from randomizer.shop.active import (
    active_shop_rewards,
    active_shop_permanent_buffs,
    active_shop_starter_defense_ids,
    active_shop_starter_unit_ids,
    active_shop_tech_ids,
    elite_force_starter_unit_ids,
    permanent_buff_snapshot,
    shop_starter_defense_ids,
    shop_starter_unit_ids,
)
from randomizer.shop.archipelago import (
    ap_automatic_reward_ids,
    ap_unit_entitlement_ids,
)
from randomizer.shop.catalogue import (
    canonical_reward_for_id,
    catalogue_entry,
    shop_catalogue,
    shop_always_available_unit_ids,
    shop_entry_available,
    shop_entry_excluded,
)
from randomizer.shop.config import SHOP_CONFIG
from randomizer.shop.economy import (
    permanent_buff_price,
    permanent_power_buff_price,
    permanent_power_price,
    permanent_unit_price,
    permanent_upgrade_price,
)
from randomizer.shop.missions import (
    generate_mission_offers,
    mission_difficulty,
    mission_classes_for_stage,
)
from randomizer.shop.mission_modifiers import (
    active_mission_modifier,
    shop_enemy_buff_block_reason,
    shop_enemy_scaling_entries,
)
from randomizer.shop.modifiers import (
    modifier_allows_faction_pool,
    modifier_allows_loadout_entry,
    modifier_difficulty,
    modifier_effects,
    modifier_forces_hardest_difficulty,
    modifier_mission_offer_count,
    modifier_shop_faction,
    stage_production_restrictions,
    PRODUCTION_RESTRICTION_LABELS,
)
from randomizer.shop.model import (
    SHOP_ACCESS_REWARD_MODE,
    RunStatus,
    ShopRewardType,
)
from randomizer.shop.persistence import ShopPersistenceError, shop_repository_for_mode
from randomizer.shop.service import ShopProgressionService
from randomizer.shop.text import gem_text
from randomizer.shop.transitions import ShopTransitionError
from randomizer.ui.cameos import ARCHIPELAGO_CAMEO_PATH
from .shop_polish_controller import ShopPolishController


SHOP_FACTION_POOLS = (
    'All Factions',
    'Allies Only',
    'Soviets Only',
    'Epsilon Only',
    'Foehn Only',
)
SHOP_FACTION_CAMPAIGNS = {
    'All Factions': 'All Campaigns',
    'Allies Only': 'Allies',
    'Soviets Only': 'Soviets',
    'Epsilon Only': 'Epsilon',
    'Foehn Only': 'Foehn',
}
SHOP_CAMPAIGN_FACTIONS = {
    campaign: label for label, campaign in SHOP_FACTION_CAMPAIGNS.items()
}
# Shop progression grants exact purchased identities. Reuse Chaos' isolated
# access pipeline internally; Shop Mode still owns its separate economy/UI.
SHOP_REWARD_MODE = SHOP_ACCESS_REWARD_MODE
class ShopController(ShopPolishController):
    def initialize_shop_controller(self):
        self.shop_config = SHOP_CONFIG
        self.select_shop_repository()
        self.shop_stage_var = tk.StringVar(value='Stage —')
        self.shop_status_var = tk.StringVar(value='Run Status: Not Started')
        self.shop_run_coins_var = tk.StringVar(value='Run Ore: 0')
        self.shop_meta_coins_var = tk.StringVar(value='Permanent Gems: 0')
        self.shop_rerolls_var = tk.StringVar(
            value='Mission Rerolls Left: 0'
        )
        self.shop_difficulty_var = tk.StringVar(value='Run Difficulty: +0')
        self.shop_message_var = tk.StringVar(value='')
        self.shop_ap_purchase_status_var = tk.StringVar(value='')
        saved_faction_pool = self.config.get('shop_faction_pool')
        if saved_faction_pool not in SHOP_FACTION_POOLS:
            saved_faction_pool = SHOP_CAMPAIGN_FACTIONS.get(
                self.campaign_var.get(), SHOP_FACTION_POOLS[0]
            )
        self.shop_faction_pool_options = SHOP_FACTION_POOLS
        self.shop_faction_pool_var = tk.StringVar(value=saved_faction_pool)
        self.shop_loadout_help_var = tk.StringVar(value='')
        self.shop_category_var = tk.StringVar(value='Offers')
        self.shop_access_view_var = tk.StringVar(value='Available')
        self.shop_buff_target_var = tk.StringVar(value='')
        self.shop_permanent_buff_target_var = tk.StringVar(value='')
        self.shop_permanent_power_buff_target_var = tk.StringVar(value='')
        self.shop_permanent_unit_filter_var = tk.StringVar(value='All')
        self.shop_permanent_power_filter_var = tk.StringVar(value='All')
        self.shop_search_var = tk.StringVar(value='')
        self.shop_loadout_search_var = tk.StringVar(value='')
        self.shop_setup_search_var = tk.StringVar(value='')
        self.shop_permanent_units_without_buffs_var = tk.BooleanVar(
            value=bool(self.config.get('shop_permanent_units_without_buffs', False))
        )
        self.shop_permanent_search_var = tk.StringVar(value='')
        self.shop_sort_var = tk.StringVar(value='Name')
        self.shop_summary_var = tk.StringVar(value='No Shop run exists.')
        self.shop_modifier_vars = {
            modifier_id: tk.BooleanVar(value=False)
            for modifier_id in self.shop_config.modifiers
            if modifier_id != 'black_market'
        }
        for variable in self.shop_modifier_vars.values():
            variable.trace_add('write', self._refresh_shop_modifier_difficulty)
        catalogue = shop_catalogue()
        self._shop_entry_by_reward_id = {
            entry.reward_id: entry for entry in catalogue
        }
        self._shop_unit_entries = tuple(
            entry for entry in catalogue
            if entry.reward_type is ShopRewardType.UNIT_ACCESS
        )
        self._shop_buff_entries = tuple(
            entry for entry in catalogue
            if entry.reward_type is ShopRewardType.UNIT_BUFF
        )
        self._shop_power_entries = tuple(
            entry for entry in catalogue
            if entry.reward_type is ShopRewardType.POWER_ACCESS
        )
        self._shop_power_buff_entries = tuple(
            entry for entry in catalogue
            if entry.reward_type is ShopRewardType.POWER_BUFF
        )
        self._shop_catalogue_rows = {}
        self._shop_catalogue_buyable = {}
        self._shop_catalogue_upgrade_targets = {}
        self._shop_loadout_upgrade_rows = {}
        self._shop_loadout_upgrade_buyable = {}
        self._shop_loadout_upgrade_details = {}
        self._shop_permanent_rows = {}
        self._shop_permanent_always_available_rows = {}
        self._shop_permanent_buyable = {}
        self._shop_permanent_power_rows = {}
        self._shop_permanent_power_buyable = {}
        self._shop_upgrade_rows = {}
        self._shop_upgrade_buyable = {}
        self._shop_permanent_buff_rows = {}
        self._shop_permanent_buff_buyable = {}
        self._shop_permanent_buff_refundable = {}
        self._shop_permanent_buff_target_ids = {}
        self._shop_permanent_power_buff_rows = {}
        self._shop_permanent_power_buff_buyable = {}
        self._shop_permanent_power_buff_refundable = {}
        self._shop_permanent_power_buff_target_ids = {}
        self._shop_setup_eligible_reward_ids = set()
        self._shop_rendered_panels = set()
        self._shop_pending_loadout_selection = set()
        self._shop_loadout_selection_initialized = False
        self._shop_current_loadout_targets = {}
        self._shop_loadout_details = {}
        self._shop_catalogue_upgrade_buttons = {}
        self._shop_loadout_upgrade_buttons = {}
        self._shop_buff_target_ids = {}
        self._shop_ap_purchase_rows = {}
        self._shop_cameo_images = {}
        self._shop_cameo_retry_after_id = None
        self._shop_cameo_retry_count = 0
        self._shop_search_refresh_after_ids = {}
        self._shop_launch_run = None
        self._shop_launch_victory_key = None
        self._shop_launch_mission_pool = ()
        self._shop_interruption_watch = None
        self.recover_idle_shop_mission()

    def shop_mode_selected(self):
        return self.progression_mode_var.get() == 'Shop Mode'

    def shop_campaign_filter(self):
        return SHOP_FACTION_CAMPAIGNS.get(
            self.shop_faction_pool_var.get(), 'All Campaigns'
        )

    def shop_run_faction_filter(self, run=None):
        if run is None:
            return self.shop_campaign_filter()
        return str(
            run.reward_settings.get('shop_faction_filter')
            or run.campaign_filter
            or 'All Campaigns'
        )

    def on_shop_faction_pool_changed(self, _event=None):
        roulette = self.shop_modifier_vars.get('faction_roulette')
        if (
            roulette is not None
            and roulette.get()
            and self.shop_campaign_filter() != 'All Campaigns'
        ):
            roulette.set(False)
            messagebox.showwarning(
                'Faction Roulette Disabled',
                'Faction Roulette requires the All Factions Shop pool. It '
                'was disabled for the selected single-faction pool.',
                parent=self,
            )
        self.save_current_launcher_config()
        self.refresh_shop_mode()

    def save_current_launcher_config(self):
        self.config['shop_faction_pool'] = self.shop_faction_pool_var.get()
        return super().save_current_launcher_config()

    def apply_portable_settings(self, config):
        result = super().apply_portable_settings(config)
        saved = self.config.get('shop_faction_pool')
        self.shop_faction_pool_var.set(
            saved if saved in SHOP_FACTION_POOLS else SHOP_FACTION_POOLS[0]
        )
        return result

    def sync_shop_workspace(self):
        if not all(hasattr(self, name) for name in (
            'shop_tab', 'mission_view_frame', 'workspace_tabs'
        )):
            return
        selected_tab = self.workspace_tabs.select()
        tabs = set(self.workspace_tabs.tabs())
        shop_tab = str(self.shop_tab)
        mission_tab = str(self.mission_view_frame)
        advanced_tab = (
            str(self.advanced_tab) if hasattr(self, 'advanced_tab') else ''
        )
        if hasattr(self, 'seed_action_button'):
            self.seed_action_button.configure(
                text=(
                    'Start Shop Mode'
                    if self.shop_mode_selected()
                    else 'Generate Seed'
                )
            )
        if self.shop_mode_selected():
            replace_selected_tab = selected_tab == mission_tab
            if hasattr(self, 'settings_tab'):
                self.workspace_tabs.tab(self.settings_tab, text='Shop Setup')
            if mission_tab in tabs:
                self.workspace_tabs.forget(self.mission_view_frame)
            tabs = set(self.workspace_tabs.tabs())
            if shop_tab not in tabs:
                self.workspace_tabs.insert(0, self.shop_tab, text='Shop Mode')
            else:
                self.workspace_tabs.tab(self.shop_tab, text='Shop Mode')
            tabs = set(self.workspace_tabs.tabs())
            if advanced_tab and advanced_tab not in tabs:
                self.workspace_tabs.add(self.advanced_tab, text='Advanced')
            if replace_selected_tab:
                needs_setup = bool(
                    self.shop_run is None
                    or self.shop_run.status is not RunStatus.ACTIVE
                )
                self.workspace_tabs.select(
                    self.settings_tab if needs_setup else self.shop_tab
                )
            self.sync_shop_settings_view()
            self.on_workspace_tab_changed()
            self.refresh_shop_mode()
            return

        replace_selected_tab = selected_tab == shop_tab
        if hasattr(self, 'settings_tab'):
            self.workspace_tabs.tab(self.settings_tab, text='Settings')
        if shop_tab in tabs:
            self.workspace_tabs.forget(self.shop_tab)
        tabs = set(self.workspace_tabs.tabs())
        progression_label = (
            'Grid Mode'
            if self.active_progression_mode() == 'Grid Mode'
            else 'Mission List'
        )
        if mission_tab not in tabs:
            self.workspace_tabs.insert(
                0, self.mission_view_frame, text=progression_label
            )
        else:
            self.workspace_tabs.tab(
                self.mission_view_frame, text=progression_label
            )
        tabs = set(self.workspace_tabs.tabs())
        if advanced_tab and advanced_tab not in tabs:
            if hasattr(self, 'archipelago_tab') and str(
                self.archipelago_tab
            ) in tabs:
                index = self.workspace_tabs.index(self.archipelago_tab)
                self.workspace_tabs.insert(
                    index, self.advanced_tab, text='Advanced'
                )
            else:
                self.workspace_tabs.add(self.advanced_tab, text='Advanced')
        if replace_selected_tab:
            self.workspace_tabs.select(self.mission_view_frame)
        self.sync_shop_settings_view()
        self.on_workspace_tab_changed()

    def sync_shop_settings_view(self, *, reset_scroll=False):
        if not all(hasattr(self, name) for name in (
            'settings_canvas', 'shop_settings_frame'
        )):
            return
        self.__dict__.pop('_settings_layout_signature', None)
        self.layout_settings_sections(self.settings_canvas.winfo_width())
        self.refresh_shop_settings_controls()
        if reset_scroll:
            self.settings_canvas.yview_moveto(0)

    def select_shop_repository(self):
        """Keep solo and co-op run state separate while sharing personal unlocks."""
        self.shop_repository = shop_repository_for_mode(
            coop_mode=bool(self.coop_mode_var.get()),
        )
        self.shop_service = ShopProgressionService(self.shop_repository)
        self.shop_profile, self.shop_run = self.shop_repository.load()
        self.recover_idle_shop_mission()

    def refresh_shop_settings_controls(self):
        if not hasattr(self, 'shop_setup_start_button'):
            return
        locked = (self.gameplay_settings_locked()
                  or bool(getattr(self, '_coop_lobby', None))
                  or bool(getattr(self, '_coop_busy', False)))
        active = bool(
            self.shop_run is not None
            and self.shop_run.status is RunStatus.ACTIVE
        )
        self.refresh_game_mode_navigation()
        self.shop_seed_entry.configure(
            state='disabled' if locked or active else 'normal'
        )
        self.shop_setup_start_button.configure(
            state='disabled' if active or (
                locked and not self.shop_archipelago_game_active()
            ) else 'normal',
            text='Run Active' if active else 'Start Shop Mode',
        )
        self.shop_coop_mode_check.configure(
            state='disabled' if locked or self.shop_launch_active()
            or getattr(self, '_coop_lobby', None)
            else 'normal'
        )
        self.shop_coop_player_count_combo.configure(
            state='disabled' if locked or active or getattr(self, '_coop_lobby', None)
            else 'readonly'
        )
        self.shop_faction_pool_combo.configure(
            state='disabled' if locked else 'readonly'
        )
        for name in (
            'shop_include_no_build_missions_check',
            'shop_include_no_build_production_missions_check',
            'shop_buff_allied_helpers_check',
        ):
            check = getattr(self, name, None)
            if check is not None:
                check.configure(
                    state='disabled' if locked or active else 'normal'
                )

    def on_progression_mode_changed(self, event=None):
        if getattr(self, '_coop_lobby', None) or getattr(self, '_coop_busy', False):
            self.progression_mode_var.set(getattr(
                self, '_coop_progression_mode', self.config.get('progression_mode', 'Grid Mode'),
            ))
            return
        self.sync_shop_workspace()
        self.sync_shop_settings_view(reset_scroll=True)
        result = super().on_progression_mode_changed(event)
        if (
            self.shop_mode_selected()
            or self.config.get('progression_mode') == 'Shop Mode'
        ):
            self.save_current_launcher_config()
        return result

    def on_new_seed(self):
        if self.shop_mode_selected():
            self.start_shop_run()
            return
        return super().on_new_seed()

    def shop_launch_active(self):
        return getattr(self, '_shop_launch_run', None) is not None

    def randomizer_launch_active(self):
        if self.shop_launch_active():
            return True
        return super().randomizer_launch_active()

    def active_launch_seed(self):
        if self.shop_launch_active():
            return self._shop_launch_run.seed
        return super().active_launch_seed()

    def active_launch_campaign_filter(self):
        if self.shop_launch_active():
            return self._shop_launch_run.campaign_filter
        return super().active_launch_campaign_filter()

    def launch_state_document(self):
        if self.shop_launch_active():
            run = self._shop_launch_run
            return {
                'seed': run.seed,
                'campaign_filter': run.campaign_filter,
                'progression_mode': 'Shop Mode',
                'completed_missions': list(run.completed_missions),
            }
        return super().launch_state_document()

    def active_reward_mode(self):
        run = self._shop_context_run()
        if run is not None:
            # Legacy Shop runs serialized "Standard". Never let that old
            # implementation detail restore Standard's faction translation.
            return SHOP_REWARD_MODE
        if self._shop_mode_context_selected():
            return SHOP_REWARD_MODE
        return super().active_reward_mode()

    def active_progression_mode(self):
        if self._shop_mode_context_selected():
            return 'Shop Mode'
        return super().active_progression_mode()

    def _shop_modifier_clone_seed_plan(self, run):
        existing = Counter(
            (
                str(reward.get('unit') or '').upper(),
                str(reward.get('buff_type') or ''),
            )
            for reward in active_shop_rewards(run)
            if reward.get('kind') == 'buff'
        )
        armor = {}
        damage = {}
        for target_id in active_shop_tech_ids(run):
            target = BUFF_TARGETS.get(target_id, {})
            armor_reward = canonical_reward_for_id(
                f'{target.get("label", target_id)} Armor Plating I'
            )
            if armor_reward.get('buff_type') == 'armor':
                armor[target_id] = existing[(target_id, 'armor')]
            if not target.get('weapons'):
                continue
            damage_reward = canonical_reward_for_id(
                f'{target.get("label", target_id)} Firepower I'
            )
            if damage_reward.get('buff_type') == 'damage':
                damage[target_id] = existing[(target_id, 'damage')]
        return armor, damage

    def active_reward_settings(self):
        run = self._shop_context_run()
        if run is not None:
            settings = dict(run.reward_settings)
            settings['shop_stage'] = run.stage
            settings['start_with_tier_one_units'] = True
            settings['start_with_tier_one_defenses'] = True
            settings['failure_assistance'] = False
            effects = modifier_effects(run.modifiers)
            for key in (
                'player_damage_percent',
                'player_armor_percent',
                'production_time_percent',
                'combat_production_time_percent',
                'player_cost_percent',
                'mission_starting_credits_flat',
                'demolition_charges',
                'melee_fighters',
                'one_shot_one_kill',
            ):
                value = effects[key]
                settings[f'shop_{key}'] = (
                    float(value) if key.endswith('_percent') else int(value)
                )
            production_level = self.shop_profile.upgrade_level(
                'global_production_speed'
            )
            settings['shop_production_time_percent'] /= (
                1 + production_level / 10
            )
            settings['shop_production_restrictions'] = (
                stage_production_restrictions(run)
            )
            armor_seeds, damage_seeds = self._shop_modifier_clone_seed_plan(run)
            settings['shop_modifier_armor_seed_stacks'] = armor_seeds
            settings['shop_modifier_damage_seed_stacks'] = damage_seeds
            mission_modifier = self._active_shop_mission_modifier(run)
            if mission_modifier is not None and mission_modifier.buffs_allied_helpers:
                settings['buff_allied_helpers'] = True
            return settings
        return super().active_reward_settings()

    def shop_veteran_training_rewards(self, run):
        targets = set()
        if self.shop_profile.upgrade_level('veteran_academy'):
            for reward_id in run.selected_permanent_units:
                entry = self._shop_entry_by_reward_id.get(reward_id)
                if entry is not None and entry.target_id:
                    targets.add(entry.target_id.upper())
        if modifier_effects(run.modifiers)['starter_veteran']:
            targets.update(active_shop_starter_unit_ids(run))

        rewards = []
        for target_id in sorted(targets):
            target = BUFF_TARGETS.get(target_id, {})
            reward_name = f'{target.get("label", target_id)} Veteran Training I'
            try:
                reward = dict(canonical_reward_for_id(reward_name))
            except KeyError:
                continue
            if reward.get('buff_type') == 'veteran':
                rewards.append(reward)
        return rewards

    def active_launch_rewards(self):
        if self.shop_launch_active():
            run = self._shop_launch_run
            effects = modifier_effects(run.modifiers)
            rewards = [dict(item) for item in active_shop_rewards(run)]
            starting_credit_level = self.shop_profile.upgrade_level(
                'mission_starting_credits'
            )
            rewards.extend(
                canonical_reward_for_id('Starting Credits +1,000')
                for _index in range(starting_credit_level)
            )
            mission_modifier = self._active_shop_mission_modifier(
                run
            )
            if mission_modifier is not None:
                for reward_id in mission_modifier.player_reward_ids:
                    reward = dict(canonical_reward_for_id(reward_id))
                    if reward.get('kind') == 'superweapon':
                        reward['superweapon_ignore_foreign_tech_gate'] = True
                        reward['_runtime_canonical'] = True
                    rewards.append(reward)
            rewards.extend(self.shop_veteran_training_rewards(run))
            if effects['player_armor_percent'] != 1:
                armor_seeds, _damage_seeds = (
                    self._shop_modifier_clone_seed_plan(run)
                )
                for target_id in armor_seeds:
                    target = BUFF_TARGETS.get(target_id, {})
                    reward_name = f'{target.get("label", target_id)} Armor Plating I'
                    reward = dict(canonical_reward_for_id(reward_name))
                    reward['force_direct_unit_buff'] = True
                    reward['_shop_modifier_clone_seed'] = True
                    rewards.append(reward)
            if effects['player_damage_percent'] != 1:
                _armor_seeds, damage_seeds = (
                    self._shop_modifier_clone_seed_plan(run)
                )
                for target_id in damage_seeds:
                    target = BUFF_TARGETS.get(target_id, {})
                    reward_name = f'{target.get("label", target_id)} Firepower I'
                    reward = dict(canonical_reward_for_id(reward_name))
                    reward['force_direct_unit_buff'] = True
                    reward['_shop_modifier_clone_seed'] = True
                    rewards.append(reward)
            support_factor = float(effects['support_recharge_percent'])
            if support_factor != 1.0:
                for index, reward in enumerate(rewards):
                    if (
                        reward.get('kind') == 'superweapon'
                        and reward.get('power_category') == 'aid'
                    ):
                        updated = dict(reward)
                        # Keep the launch-only factor through power buff normalization.
                        updated['_runtime_canonical'] = True
                        updated['superweapon_recharge_multiplier'] = (
                            float(updated.get(
                                'superweapon_recharge_multiplier', 1.0
                            )) * support_factor
                        )
                        rewards[index] = updated
            return rewards
        return super().active_launch_rewards()

    def _shop_mission_blocks_enemy_buffs(self, mission_code):
        return bool(self._shop_enemy_buff_block_reason(mission_code))

    def _shop_enemy_buff_block_reason(self, mission_code):
        return shop_enemy_buff_block_reason(
            self._shop_mission(mission_code), mission_code
        )

    def _shop_enemy_scaling_entries_for_offer(self, run, offer):
        return shop_enemy_scaling_entries(
            run,
            offer,
            self._shop_mission(offer.mission_code) if offer is not None else {},
            challenge_slots=self._shop_challenge_slots(),
        )

    def active_enemy_scaling_entries(self):
        run = self._shop_context_run()
        if run is not None:
            offer = next((
                item for item in run.mission_offers
                if item.mission_code == run.selected_mission_code
            ), None)
            entries = self._shop_enemy_scaling_entries_for_offer(run, offer)
            if self.archipelago_run_active():
                entries.extend(super().active_enemy_scaling_entries())
            return entries
        return super().active_enemy_scaling_entries()

    def launch_rewards_for_mission(self, code):
        if self.shop_launch_active():
            return self.active_launch_rewards()
        return super().launch_rewards_for_mission(code)

    def active_starting_rewards_for_report(self):
        run = self._shop_context_run()
        if run is not None:
            return [
                canonical_reward_for_id(reward_id)
                for reward_id in (
                    *run.selected_permanent_units,
                    *run.permanent_power_unlocks_snapshot,
                )
            ]
        return super().active_starting_rewards_for_report()

    def active_progression_rewards_for_report(self):
        run = self._shop_context_run()
        if run is not None:
            reward_ids = [
                *ap_automatic_reward_ids(run.ap_entitlements_snapshot),
                *run.random_starting_unit_unlocks,
                *(
                    item.reward_id
                    for item in active_shop_permanent_buffs(run)
                    for _index in range(item.stacks)
                ),
                *(item.reward_id for item in run.run_purchases),
                *(item.reward_id for item in run.run_buffs),
                *(
                    item.reward_id
                    for item in run.starting_draft_buffs
                    for _index in range(item.stacks)
                ),
            ]
            return [canonical_reward_for_id(item) for item in reward_ids]
        return super().active_progression_rewards_for_report()

    def active_starting_tier_one_unit_ids(self):
        run = self._shop_context_run()
        if run is not None:
            return list(active_shop_starter_unit_ids(run))
        if self._shop_mode_context_selected():
            return []
        return super().active_starting_tier_one_unit_ids()

    def active_starting_tier_one_defense_ids(self):
        run = self._shop_context_run()
        if run is not None:
            return list(active_shop_starter_defense_ids(run))
        if self._shop_mode_context_selected():
            return []
        return super().active_starting_tier_one_defense_ids()

    def randomize_unit_access_enabled(self):
        if self._shop_mode_context_selected():
            return True
        return super().randomize_unit_access_enabled()

    def active_standard_starter_families(self):
        run = self._shop_context_run()
        if run is not None:
            return tuple(STANDARD_STARTER_FAMILIES_BY_CAMPAIGN.get(
                run.campaign_filter,
                ('allies', 'soviets', 'epsilon'),
            ))
        return super().active_standard_starter_families()

    def share_chaos_role_buffs_enabled(self):
        run = self._shop_context_run()
        if run is not None:
            return bool(
                (
                    run.reward_mode == 'Chaos'
                    or run.campaign_filter == 'All Campaigns'
                )
                and run.reward_settings.get('share_chaos_role_buffs', False)
            )
        return super().share_chaos_role_buffs_enabled()

    def foehn_standard_bundles_enabled(self):
        run = self._shop_context_run()
        if run is not None:
            return False
        return super().foehn_standard_bundles_enabled()

    def failure_assistance_enabled(self):
        if self._shop_mode_context_selected():
            return False
        return super().failure_assistance_enabled()

    def mission_failure_stack(self, code):
        if self._shop_mode_context_selected():
            return 0
        return super().mission_failure_stack(code)

    def cache_mission_assistance_units(self, code, unit_ids):
        if self._shop_mode_context_selected():
            return
        return super().cache_mission_assistance_units(code, unit_ids)

    def enemy_scaling_dashboard_rows(self):
        return super().enemy_scaling_dashboard_rows()

    def enemy_reward_application_records(self):
        run = self._shop_context_run()
        if run is not None:
            return run.enemy_reward_applications
        if self._shop_mode_context_selected():
            return {}
        return super().enemy_reward_application_records()

    def record_enemy_reward_applications(self, code, applications):
        if self.shop_launch_active():
            normalized = self.normalize_enemy_reward_applications(
                code, applications
            )
            records = dict(self._shop_launch_run.enemy_reward_applications)
            if records.get(code) == normalized:
                return
            records[code] = normalized
            run = replace(
                self._shop_launch_run,
                enemy_reward_applications=records,
            )
            self.shop_repository.save_run(run)
            self._shop_launch_run = run
            self.shop_run = run
            self._enemy_buffs_view_dirty = True
            return
        return super().record_enemy_reward_applications(code, applications)

    def _shop_reroll_capacity(self):
        run = self.__dict__.get('shop_run')
        if run is not None and modifier_effects(
            run.modifiers
        )['disable_rerolls']:
            return 0
        level = self.shop_profile.upgrade_level('mission_reroll')
        per_level = self.shop_config.permanent_upgrades[
            'mission_reroll'
        ].effects['rerolls_per_level']
        return level * int(per_level)

    def _shop_difficulty_assist_capacity(self):
        run = self.__dict__.get('shop_run')
        if run is not None and modifier_effects(
            run.modifiers
        )['disable_assists']:
            return 0
        level = self.shop_profile.upgrade_level('mission_difficulty_assist')
        per_level = self.shop_config.permanent_upgrades[
            'mission_difficulty_assist'
        ].effects['assists_per_level']
        return level * int(per_level)

    def _shop_challenge_slots(self):
        definition = self.shop_config.permanent_upgrades[
            'permanent_challenge_slots'
        ]
        return self.shop_profile.upgrade_level(
            'permanent_challenge_slots'
        ) * int(definition.effects['slots_per_level'])

    def _active_shop_mission_modifier(self, run):
        return active_mission_modifier(
            run, challenge_slots=self._shop_challenge_slots(),
            mission=self._shop_mission(run.selected_mission_code) if run is not None else None,
        )

    def shop_mission_difficulty_label(self, run, mission_code):
        if run is None:
            return 'Casual'
        if modifier_forces_hardest_difficulty(run.modifiers):
            return DIFFICULTIES[-1][0]
        return mission_difficulty(
            run.seed,
            run.stage,
            mission_code,
            run_length=run.run_length,
        )

    def shop_mission_difficulty_value(self, run, mission_code):
        return dict(DIFFICULTIES).get(
            self.shop_mission_difficulty_label(run, mission_code),
            0,
        )

    def shop_eased_difficulty_labels(self, run, mission_code):
        labels = [name for name, _value in DIFFICULTIES]
        current = self.shop_mission_difficulty_label(run, mission_code)
        try:
            index = labels.index(current)
        except ValueError:
            index = 0
        return current, labels[max(0, index - 1)]

    def get_selected_difficulty_value(self):
        run = self.__dict__.get('_shop_launch_run')
        if run is None or not run.selected_mission_code:
            return super().get_selected_difficulty_value()
        value = self.shop_mission_difficulty_value(
            run, run.selected_mission_code
        )
        if modifier_forces_hardest_difficulty(run.modifiers):
            return value
        if run.assisted_mission_code == run.selected_mission_code:
            return max(0, value - 1)
        return value

    def _shop_mission(self, code):
        return self._mission_by_code.get(str(code).upper(), {})

    def _shop_archipelago_reward_settings(self):
        if self.archipelago_progression_mode() == 'Shop Mode':
            return self.state.get('reward_settings') or {}
        return {}

    def _shop_entry_available(self, entry, run=None, *, stock=False):
        settings = run.reward_settings if run is not None else self._shop_archipelago_reward_settings()
        if shop_entry_excluded(entry, settings):
            return False
        if run is None:
            reward_mode = SHOP_REWARD_MODE
            campaign_filter = self.shop_campaign_filter()
        else:
            reward_mode = SHOP_REWARD_MODE
            campaign_filter = self.shop_run_faction_filter(run)
            effects = modifier_effects(run.modifiers)
            if stock:
                campaign_filter = modifier_shop_faction(
                    run.modifiers,
                    run.stage,
                    campaign_filter,
                    run_key=f'{run.seed}:{run.run_id}',
                )
                if (
                    effects['cross_faction_power_offers']
                    and entry.reward_type is ShopRewardType.POWER_ACCESS
                ):
                    campaign_filter = 'All Campaigns'
            elif (
                effects['rotate_shop_faction']
                and entry.reward_type in {
                    ShopRewardType.UNIT_BUFF,
                    ShopRewardType.POWER_BUFF,
                }
            ):
                campaign_filter = 'All Campaigns'
        return shop_entry_available(
            entry,
            campaign_filter=campaign_filter,
            reward_mode=reward_mode,
            strict_faction=True,
        )

    def _set_shop_message(self, message, *, error=False):
        self.shop_message_var.set(str(message))
        if hasattr(self, 'append_log'):
            self.append_log(str(message), error=error)

    def refresh_shop_mode(self, *_args):
        if not hasattr(self, 'shop_stage_var'):
            return
        self.shop_profile, self.shop_run = self.shop_repository.load()
        self.shop_run = self._repair_shop_mission_offers(self.shop_run)
        ap_identity, ap_reward_ids = self.archipelago_shop_context()
        if self.shop_run is not None and self.shop_run.status is RunStatus.ACTIVE:
            self.shop_run = self.shop_service.sync_archipelago_entitlements(
                ap_identity, ap_reward_ids, current_run=self.shop_run
            )
        run = self.shop_run
        if run is None:
            self.shop_stage_var.set(
                f'Stage — / {self.next_shop_run_length()}' if self.next_shop_run_length() else 'Campaign: ALL missions'
            )
            self.shop_status_var.set('Run Status: Not Started')
            self.shop_run_coins_var.set('Run Ore: 0')
        else:
            self.shop_stage_var.set(
                f'Endless Stage {run.stage}' if run.endless else
                f'Stage {run.stage} / {run.run_length}'
            )
            self.shop_status_var.set(
                f'Run Status: {run.status.value.title()}'
            )
            self.shop_run_coins_var.set(f'Run Ore: {run.run_coins}')
        if hasattr(self, 'shop_status_label'):
            status_style = (
                'Shop.Status.TLabel'
                if run is None or run.status is RunStatus.ACTIVE
                else 'Error.TLabel'
                if run.status is RunStatus.FAILED
                else 'Shop.Gem.TLabel'
            )
            self.shop_status_label.configure(style=status_style)
        self.shop_meta_coins_var.set(
            f'Permanent Gems: {self.shop_profile.meta_coins}'
        )
        capacity = self._shop_reroll_capacity()
        used = run.rerolls_used if run is not None else 0
        self.shop_rerolls_var.set(
            f'Mission Rerolls Left: {max(0, capacity - used)}'
        )
        if hasattr(self, 'shop_choices_frame'):
            self.shop_choices_frame.configure(
                text=(
                    f'Mission Choices — Stage {run.stage} / {run.run_length}'
                    if run is not None else 'Mission Choices'
                )
            )
        if hasattr(self, 'shop_run_ended_frame'):
            self.shop_start_endless_button.configure(
                state='normal' if (run is not None and
                    run.status is RunStatus.COMPLETED and
                    not run.ap_identity and
                    not getattr(self, '_coop_lobby', None) and
                    not self.archipelago_run_active()) else 'disabled'
            )
            if run is not None and run.status is not RunStatus.ACTIVE:
                self.shop_choices_frame.grid_remove()
                self.shop_actions_frame.grid_remove()
                self.shop_run_ended_frame.grid()
                if run.status is RunStatus.FAILED:
                    self.shop_run_ended_title_label.configure(
                        style='Error.TLabel'
                    )
                    self.shop_run_ended_title_var.set('RUN ENDED')
                    if run.failed_mission_code == 'GAVE_UP':
                        detail = f'Run ended at stage {run.failed_stage}.'
                    else:
                        mission = self._shop_mission(
                            run.failed_mission_code
                        )
                        mission_name = (
                            mission.get('title') or run.failed_mission_code
                        )
                        detail = (
                            f'Mission failed at stage {run.failed_stage}: '
                            f'{mission_name}'
                        )
                    if self.shop_profile.salvaged_run_coins:
                        detail += (
                            f'\nRecovery Salvage banked: '
                            f'{self.shop_profile.salvaged_run_coins} Ore.'
                        )
                    self.shop_run_ended_detail_var.set(
                        f'{detail}\nStart a new run when ready.'
                    )
                else:
                    self.shop_run_ended_title_label.configure(
                        style='Shop.Gem.TLabel'
                    )
                    self.shop_run_ended_title_var.set('RUN COMPLETE')
                    self.shop_run_ended_detail_var.set(
                        f'All {run.run_length} stages completed.\n'
                        'Start a new run when ready.'
                    )
            else:
                self.shop_run_ended_frame.grid_remove()
                self.shop_choices_frame.grid()
                self.shop_actions_frame.grid()
        if self.shop_mode_selected():
            self._refresh_shop_missions()
            self._shop_setup_dirty = True
            self.refresh_visible_shop_setup()
            self._refresh_shop_modifier_difficulty()
        if hasattr(self, 'header_summary_var'):
            self.update_header_summary()
        self.sync_shop_ap_panel()
        self._shop_rendered_panels.clear()
        self.refresh_visible_shop_panel()
        self.refresh_shop_settings_controls()
        if hasattr(self, 'shop_debug_mission_combo'):
            self.refresh_shop_debug_completion_choices()
        self.refresh_progress_view()
        self._shop_workspace_signature = self.shop_workspace_signature()

    def shop_workspace_signature(self):
        """Detect external changes without reloading the same run on every visit."""
        paths = self.shop_repository.paths
        stamps = []
        for path in (paths.profile, paths.run, paths.transaction):
            try:
                stat = path.stat()
            except FileNotFoundError:
                stamps.append(None)
            except OSError:
                # A failed stat cannot establish that the saved run is current.
                return None
            else:
                stamps.append((stat.st_mtime_ns, stat.st_size))
        return paths, stamps, self.archipelago_shop_context()

    def refresh_shop_tab_if_changed(self):
        if self.workspace_tabs.select() != str(self.shop_tab):
            return
        signature = self.shop_workspace_signature()
        if signature is None or signature != self.__dict__.get('_shop_workspace_signature'):
            self.refresh_shop_mode()
        else:
            self.refresh_visible_shop_panel()

    def refresh_shop_artwork(self):
        """Resolve placeholder icons without reloading the run or mission cards."""
        if not self.__dict__.pop('_shop_artwork_pending', False):
            return
        self._shop_setup_dirty = True
        self._shop_rendered_panels.clear()
        self.refresh_visible_shop_setup()
        self.refresh_visible_shop_panel()

    def refresh_visible_shop_panel(self, _event=None):
        """Build large Shop tables only when their panel is displayed."""
        if (
            not hasattr(self, 'shop_panels')
            or self.workspace_tabs.select() != str(self.shop_tab)
        ):
            return
        panel = self.shop_panels.select()
        if panel in self._shop_rendered_panels:
            return
        if panel == str(self.shop_run_panel):
            self.refresh_shop_catalogue()
        elif panel == str(self.shop_loadout_panel):
            if self.__dict__.get('_shop_loadout_upgrade_target'):
                self._refresh_shop_loadout_upgrade_view()
            else:
                self._refresh_shop_loadout()
        elif panel == str(self.shop_permanent_panel):
            self._refresh_permanent_shop()
        elif panel == str(self.shop_ap_panel):
            self._refresh_archipelago_shop_purchases()
        elif panel in (str(self.shop_summary_panel), str(self.shop_history_panel)):
            self._refresh_shop_history()
        self._shop_rendered_panels.add(panel)

    def refresh_visible_shop_setup(self):
        """Defer the setup table until its workspace tab is visible."""
        if (
            self.__dict__.get('_shop_setup_dirty', True)
            and hasattr(self, 'settings_tab')
            and self.workspace_tabs.select() == str(self.settings_tab)
        ):
            self._refresh_shop_setup()

    def schedule_shop_search_refresh(self, view):
        """Coalesce typing into one table rebuild after a short pause."""
        pending = self._shop_search_refresh_after_ids.pop(view, None)
        if pending is not None:
            self.after_cancel(pending)

        def refresh():
            self._shop_search_refresh_after_ids.pop(view, None)
            panel = {
                'catalogue': self.shop_run_panel,
                'loadout': self.shop_loadout_panel,
                'permanent': self.shop_permanent_panel,
            }.get(view)
            if panel is not None:
                self._shop_rendered_panels.discard(str(panel))
            if panel is not None and (
                self.workspace_tabs.select() != str(self.shop_tab)
                or self.shop_panels.select() != str(panel)
            ):
                return
            {
                'catalogue': self.refresh_shop_catalogue,
                'loadout': self._refresh_shop_loadout,
                'setup': self._refresh_shop_setup,
                'permanent': self._refresh_permanent_shop,
            }[view]()

        self._shop_search_refresh_after_ids[view] = self.after(120, refresh)

    def cancel_shop_search_refresh(self, view):
        pending = self._shop_search_refresh_after_ids.pop(view, None)
        if pending is not None:
            self.after_cancel(pending)

    def refresh_shop_debug_completion_choices(self):
        """Populate hidden developer picker from current mission choices."""
        if not hasattr(self, 'shop_debug_mission_combo'):
            return
        run = self.shop_repository.load_run()
        offers = (
            tuple(run.mission_offers)
            if run is not None and run.status is RunStatus.ACTIVE
            else ()
        )
        if run is not None and run.mission_committed:
            offers = tuple(
                offer for offer in offers
                if offer.mission_code == run.selected_mission_code
            )
        previous_code = self.shop_debug_mission_codes.get(
            self.shop_debug_mission_var.get(),
            '',
        )
        labels = []
        code_by_label = {}
        for offer in offers:
            code = str(offer.mission_code or '').upper()
            mission = self._shop_mission(code)
            title = str(mission.get('title') or code)
            label = f'{title} [{code}]'
            labels.append(label)
            code_by_label[label] = code
        self.shop_debug_mission_codes = code_by_label
        self.shop_debug_mission_combo.configure(
            values=labels,
            state='readonly' if labels else 'disabled',
        )
        selected_code = (
            str(run.selected_mission_code or '').upper()
            if run is not None and run.mission_committed
            else previous_code
        )
        selected_label = next(
            (
                label for label, code in code_by_label.items()
                if code == selected_code
            ),
            labels[0] if labels else '',
        )
        self.shop_debug_mission_var.set(selected_label)
        self.shop_debug_complete_button.configure(
            state='normal' if labels else 'disabled'
        )

    def _shop_unit_id_for_item(self, item_id):
        entry = catalogue_entry(canonical_reward_for_id(item_id))
        if entry is not None and entry.reward_type in {
            ShopRewardType.UNIT_ACCESS,
            ShopRewardType.UNIT_BUFF,
        }:
            return entry.target_id
        raw = str(item_id or '').upper()
        return raw if raw and ' ' not in raw else ''

    def _shop_power_cameo_for_item(self, item_id):
        reward = canonical_reward_for_id(item_id)
        entry = catalogue_entry(reward)
        if entry is None or entry.reward_type not in {
            ShopRewardType.POWER_ACCESS,
            ShopRewardType.POWER_BUFF,
        }:
            return '', '', ''
        power_id = str(
            reward.get('cameo_superweapon')
            or reward.get('superweapon')
            or entry.target_id
            or ''
        ).upper()
        sidebar_override = str(
            (reward.get('superweapon_rules') or {}).get('SidebarPCX') or ''
        )
        return (
            power_id,
            str(reward.get('superweapon_sidebar_image') or ''),
            sidebar_override,
        )

    def _schedule_shop_cameo_retry(self):
        if (
            self._shop_cameo_retry_after_id is not None
            or self._shop_cameo_retry_count >= 20
            or not cameo_extraction_pending()
        ):
            return
        self._shop_cameo_retry_count += 1

        def retry():
            self._shop_cameo_retry_after_id = None
            if hasattr(self, 'shop_stage_var'):
                self.refresh_shop_mode()

        self._shop_cameo_retry_after_id = self.after(1000, retry)

    def _prepare_shop_unit_cameos(self, item_ids):
        misses = self._cameo_loader.misses
        item_ids = tuple(str(item_id) for item_id in item_ids)
        unit_by_item = {
            item_id: self._shop_unit_id_for_item(item_id)
            for item_id in item_ids
        }
        power_by_item = {
            item_id: self._shop_power_cameo_for_item(item_id)
            for item_id in item_ids
        }
        unit_ids = {
            unit_id for unit_id in unit_by_item.values() if unit_id
        }
        missing = [
            unit_id for unit_id in unit_ids
            if not self._shop_cameo_images.get(f'unit:{unit_id}')
        ]
        if missing:
            try:
                paths = ensure_unit_cameos(missing)
            except Exception:
                paths = {}
            for unit_id in missing:
                path = paths.get(unit_id)
                if not path:
                    self._shop_cameo_images[f'unit:{unit_id}'] = None
                    continue
                try:
                    self._shop_cameo_images[f'unit:{unit_id}'] = tk.PhotoImage(
                        master=self, file=str(path)
                    )
                except tk.TclError:
                    self._shop_cameo_images[f'unit:{unit_id}'] = None
        power_ids = {
            power_id
            for power_id, _asset_name, _sidebar_override
            in power_by_item.values()
            if power_id
        }
        power_sidebar_overrides = {
            power_id: sidebar_override
            for power_id, _asset_name, sidebar_override
            in power_by_item.values()
            if power_id and sidebar_override
        }
        power_paths = {}
        missing_power_ids = [
            power_id for power_id in power_ids
            if not self._shop_cameo_images.get(f'power:{power_id}')
        ]
        if missing_power_ids:
            try:
                power_paths = ensure_superweapon_cameos(
                    missing_power_ids, power_sidebar_overrides
                )
            except Exception:
                power_paths = {}
            for power_id in missing_power_ids:
                path = power_paths.get(power_id)
                if not path:
                    self._shop_cameo_images[f'power:{power_id}'] = None
                    continue
                try:
                    self._shop_cameo_images[f'power:{power_id}'] = tk.PhotoImage(
                        master=self, file=str(path)
                    )
                except tk.TclError:
                    self._shop_cameo_images[f'power:{power_id}'] = None
        for item_id, (
            power_id, asset_name, _sidebar_override
        ) in power_by_item.items():
            if not power_id or not asset_name:
                continue
            cache_key = f'power:{power_id}'
            if self._shop_cameo_images.get(cache_key):
                continue
            try:
                path = custom_sidebar_preview(asset_name)
                self._shop_cameo_images[cache_key] = tk.PhotoImage(
                    master=self, file=str(path)
                )
            except Exception:
                self._shop_cameo_images[cache_key] = None
        if any(
            not self._shop_cameo_images.get(f'unit:{unit_id}')
            for unit_id in unit_ids
        ) or any(
            not self._shop_cameo_images.get(f'power:{power_id}')
            for power_id in power_ids
        ):
            self._schedule_shop_cameo_retry()
        else:
            self._shop_cameo_retry_count = 0
        if self._cameo_loader.misses != misses:
            self._shop_artwork_pending = True
        return {
            item_id: (
                self._shop_cameo_images.get(
                    f'power:{power_by_item[item_id][0]}'
                )
                if power_by_item[item_id][0]
                else self._shop_cameo_images.get(
                    f'unit:{unit_by_item[item_id]}'
                )
            )
            for item_id in item_ids
        }

    def _shop_archipelago_cameo(self):
        cache_key = 'archipelago:item'
        if cache_key not in self._shop_cameo_images:
            try:
                self._shop_cameo_images[cache_key] = tk.PhotoImage(
                    master=self,
                    file=str(ARCHIPELAGO_CAMEO_PATH),
                )
            except tk.TclError:
                self._shop_cameo_images[cache_key] = None
        return self._shop_cameo_images[cache_key]

    def give_up_shop_run(self):
        if getattr(self, '_coop_lobby', None):
            self._set_shop_message('Disconnect co-op before ending your personal Shop run.')
            return
        run = self.shop_run
        if (
            run is None
            or run.status is not RunStatus.ACTIVE
            or self.shop_launch_active()
        ):
            return
        if not messagebox.askyesno(
            'Give Up Shop Run?',
            'End this run now?\n\n'
            'Run Ore and run purchases will be abandoned. '
            'Permanent Gems and permanent unlocks are kept.',
            parent=self,
        ):
            return
        try:
            self.shop_service.give_up_run()
        except ShopTransitionError as exc:
            self._set_shop_message(exc, error=True)
        else:
            self._set_shop_message(
                f'Gave up Shop run at stage {run.stage}. You can start a new run.'
            )
        self.refresh_shop_mode()
        if self.shop_run is not None and self.shop_run.status is not RunStatus.ACTIVE:
            self.workspace_tabs.select(self.settings_tab)
            self.sync_shop_settings_view(reset_scroll=True)

    def open_shop_permanent_upgrades(self):
        self.sync_shop_workspace()
        self.workspace_tabs.select(self.shop_tab)
        self.shop_panels.select(self.shop_permanent_panel)
        self.shop_permanent_tabs.select(self.shop_permanent_upgrades_panel)

    def open_selected_permanent_unit_buffs(self):
        selected = self.shop_permanent_unit_tree.selection()
        if not selected:
            return
        core_label = self._shop_permanent_always_available_rows.get(selected[0])
        reward_id = core_label or self._shop_permanent_rows.get(selected[0], '')
        if not core_label and reward_id not in self.shop_profile.permanent_unit_unlocks:
            return
        self.shop_permanent_search_var.set('')
        self.shop_permanent_buff_target_var.set(reward_id)
        active_run = bool(
            self.shop_run is not None
            and self.shop_run.status is RunStatus.ACTIVE
        )
        self._refresh_permanent_buffs(active_run)
        self.shop_permanent_tabs.select(self.shop_permanent_buffs_panel)

    def show_shop_permanent_units(self):
        self.shop_permanent_tabs.select(self.shop_permanent_units_panel)

    def open_selected_permanent_power_buffs(self):
        selected = self.shop_permanent_power_tree.selection()
        if not selected:
            return
        reward_id = self._shop_permanent_power_rows.get(selected[0], '')
        if reward_id not in self.shop_profile.permanent_power_unlocks:
            return
        self.shop_permanent_search_var.set('')
        self.shop_permanent_power_buff_target_var.set(reward_id)
        active_run = bool(
            self.shop_run is not None
            and self.shop_run.status is RunStatus.ACTIVE
        )
        self._refresh_permanent_power_buffs(active_run)
        self.shop_permanent_tabs.select(
            self.shop_permanent_power_buffs_panel
        )

    def show_shop_permanent_powers(self):
        self.shop_permanent_tabs.select(self.shop_permanent_powers_panel)

    def reset_shop_profile(self):
        if getattr(self, '_coop_lobby', None):
            self._set_shop_message('Disconnect co-op before resetting your Shop profile.')
            return
        if self.shop_launch_active():
            self._set_shop_message(
                'Close the running mission before resetting the Shop profile.',
                error=True,
            )
            return
        if not messagebox.askyesno(
            'Reset Shop Profile?',
            'This permanently deletes all Shop Gems, permanent units and '
            'powers, permanent buffs, upgrades, lifetime totals, and the current '
            'Shop run. This cannot be undone.\n\nReset everything?',
            parent=self,
        ):
            return
        try:
            self.shop_profile, self.shop_run = self.shop_service.reset_profile()
        except (OSError, ShopPersistenceError) as exc:
            self._set_shop_message(f'Profile reset failed: {exc}', error=True)
            return
        self._shop_pending_loadout_selection.clear()
        self._shop_loadout_selection_initialized = True
        self._set_shop_message('Shop profile and current run reset.')
        self.refresh_shop_mode()

    def _repair_shop_mission_offers(self, run):
        if run is not None and run.reward_settings.get('classic_mission_order'):
            return run
        if (
            run is None
            or run.status is not RunStatus.ACTIVE
            or run.mission_committed
            or not self.missions
            or (self.coop_mode_var.get() and self.coop_guest_connected())
        ):
            return run
        allowed = (
            {offer.economy_class for offer in run.mission_offers}
            if run.allow_repeats else
            mission_classes_for_stage(run.stage, run.run_length)
        )
        offer_count = modifier_mission_offer_count(run.modifiers)
        offers_valid = bool(
            len(run.mission_offers) == offer_count
            and all(
                offer.economy_class in allowed
                for offer in run.mission_offers
            )
        )
        if offers_valid:
            return run
        offers = generate_mission_offers(
            self._shop_run_mission_pool(run),
            run_seed=run.seed,
            classic_order=run.reward_settings.get('classic_mission_order', ()),
            stage=run.stage,
            run_length=run.run_length,
            completed_codes=run.completed_missions,
            repeat_completed=run.allow_repeats,
            unrestricted=run.allow_repeats,
            reroll_count=run.rerolls_used,
            offer_count=offer_count,
        )
        if len(offers) != offer_count:
            return run
        repaired = replace(
            run,
            mission_offers=offers,
            selected_mission_code='',
        )
        self.shop_repository.save_run(repaired)
        self._set_shop_message(
            f'Updated mission choices for Shop stage {run.stage}.'
        )
        return repaired

    def reroll_shop_mission(self, index):
        if self.shop_run and self.shop_run.reward_settings.get('classic_mission_order'):
            self._set_shop_message('Classic Shop follows the saved campaign order.')
            return
        if self.coop_mode_var.get() and self.coop_guest_connected():
            self._set_shop_message('Host controls co-op Shop mission rerolls.')
            return
        if self.shop_launch_active():
            self._set_shop_message('Wait for current mission process to close.')
            return
        run = self.shop_run
        if run is None:
            self.shop_loadout_upgrade_button.configure(state='disabled')
            return
        try:
            mission_pool = self._shop_run_mission_pool(run)
            index = int(index)
            replaced = run.mission_offers[index]
            kept_codes = tuple(
                offer.mission_code
                for offer_index, offer in enumerate(run.mission_offers)
                if offer_index != index
            )
            replacement = generate_mission_offers(
                mission_pool,
                run_seed=run.seed,
                classic_order=run.reward_settings.get('classic_mission_order', ()),
                stage=run.stage,
                run_length=run.run_length,
                completed_codes=kept_codes if run.allow_repeats else run.completed_missions + kept_codes,
                unrestricted=run.allow_repeats,
                reroll_count=run.rerolls_used + 1,
                previous_offer_codes=(replaced.mission_code,),
                offer_count=1,
            )
            if len(replacement) != 1:
                raise ShopTransitionError('No replacement mission is available')
            offers = list(run.mission_offers)
            offers[index] = replacement[0]
            self.shop_service.reroll(
                offers, replaced_mission_code=replaced.mission_code
            )
        except (IndexError, ShopTransitionError, ValueError) as exc:
            self._set_shop_message(exc, error=True)
        else:
            self._set_shop_message(
                f'Rerolled only {replaced.mission_code}; other choices kept.'
            )
            if self.coop_mode_var.get():
                self.coop_publish_shop_stage()
        self.refresh_shop_mode()

    def reroll_shop_missions(self):
        self._set_shop_message('Use Reroll This Mission under chosen card.')

    def ease_shop_mission(self, index):
        if self.coop_mode_var.get() and self.coop_guest_connected():
            self._set_shop_message('Host controls co-op Shop difficulty assists.')
            return
        run = self.shop_run
        if run is None:
            return
        try:
            code = run.mission_offers[int(index)].mission_code
            self.shop_service.ease_mission(code)
        except (IndexError, ShopTransitionError, ValueError) as exc:
            self._set_shop_message(exc, error=True)
        else:
            normal, eased = self.shop_eased_difficulty_labels(run, code)
            self._set_shop_message(
                f'{code} eased from {normal} to {eased}; reward unchanged.'
            )
            if self.coop_mode_var.get():
                self.coop_publish_shop_stage()
        self.refresh_shop_mode()

    def on_launch_selected(self):
        if self.shop_mode_selected():
            self.launch_selected_shop_mission()
            return
        return super().on_launch_selected()

    def launch_shop_mission(self, index):
        """Select and launch one offer directly from its mission card."""
        if self.coop_mode_var.get() and self.shop_mode_selected():
            self._advance_coop_shop_mission(index)
            return
        if self.shop_launch_active():
            self._set_shop_message('Another mission is already running.')
            return
        self.shop_profile, run = self.shop_repository.load()
        self.shop_run = run
        try:
            if run is None or run.status is not RunStatus.ACTIVE:
                raise ShopTransitionError('No active Shop run can be launched')
            code = self.shop_mission_cards[int(index)]['code']
            if not code:
                raise ShopTransitionError('No mission exists in this slot')
            if run.mission_committed:
                if run.selected_mission_code != code:
                    raise ShopTransitionError(
                        'Current Shop stage is committed to mission '
                        f'{run.selected_mission_code}'
                    )
            else:
                self.shop_service.select_mission(code)
        except (IndexError, ShopTransitionError, ValueError) as exc:
            self._set_shop_message(exc, error=True)
            self.refresh_shop_mode()
            return
        self.launch_selected_shop_mission()

    def _advance_coop_shop_mission(self, index):
        if self.coop_guest_connected():
            self.suggest_coop_shop_mission(index)
            return
        self.shop_profile, run = self.shop_repository.load()
        try:
            if run is None or run.status is not RunStatus.ACTIVE:
                raise ShopTransitionError('Start an active co-op Shop run first')
            code = self.shop_mission_cards[int(index)]['code']
            if code not in {offer.mission_code for offer in run.mission_offers}:
                raise ShopTransitionError('Select a current co-op Shop offer')
            if not run.mission_committed and run.selected_mission_code != code:
                self.shop_run = self.shop_service.select_mission(code)
                self.coop_publish_shop_stage()
                self._set_shop_message(f'Selected {code}; click again to commit.')
                self.refresh_shop_mode()
                return
            lobby = getattr(self, '_coop_lobby', None)
            if not (lobby and lobby.connected and getattr(self, '_coop_shop_ready', False)):
                raise ShopTransitionError('Connect a guest with the same Shop seed and stage first')
            if not run.mission_committed:
                self.shop_run = self.shop_service.commit_mission(code)
                self.coop_publish_shop_stage()
                self._set_shop_message(f'Committed {code}; wait for guest, then launch.')
                self.refresh_shop_mode()
                return
            if run.selected_mission_code != code:
                raise ShopTransitionError('Shop stage is committed to another mission')
            if self.shop_launch_active() or getattr(self, '_coop_busy', False):
                raise ShopTransitionError('Another co-op Shop game is running')
            process = getattr(self, 'active_game_process', None)
            if process is not None and process.poll() is None:
                raise ShopTransitionError('Close the current game first')
            mission = self._shop_mission(code)
            if not mission.get('coop_name'):
                raise ShopTransitionError('Selected offer is not a co-op map')
            self._shop_launch_run = run
            self._shop_launch_victory_key = None
            self._shop_launch_mission_pool = tuple(self._shop_run_mission_pool(run))
            self._start_coop_game('host', code)
        except (IndexError, ValueError, ShopTransitionError) as exc:
            self._set_shop_message(exc, error=True)


    def launch_selected_shop_mission(self):
        if self.coop_mode_var.get() and self.shop_mode_selected():
            run = self.shop_repository.load_run()
            code = str(getattr(run, 'selected_mission_code', '') or '')
            index = next((index for index, card in enumerate(self.shop_mission_cards)
                          if card['code'] == code), None)
            if index is None:
                self._set_shop_message('Select a co-op Shop offer first.', error=True)
                return
            self._advance_coop_shop_mission(index)
            return
        self.shop_profile, run = self.shop_repository.load()
        self.shop_run = run
        try:
            process = getattr(self, 'active_game_process', None)
            if process is not None and process.poll() is None:
                raise ShopTransitionError('Another mission is already running')
            missing = [
                path for path in (GAME_LAUNCHER_EXE, GAME_EXE)
                if not path.exists()
            ]
            if missing:
                raise ShopTransitionError(
                    'Missing launch executable(s): '
                    + ', '.join(str(path) for path in missing)
                )
            if run is None or run.status is not RunStatus.ACTIVE:
                raise ShopTransitionError('No active Shop run can be launched')
            code = str(run.selected_mission_code or '').upper()
            offered = {offer.mission_code for offer in run.mission_offers}
            if not code or code not in offered:
                raise ShopTransitionError(
                    'Select one current Shop mission before launching'
                )
            if not run.allow_repeats and code in set(run.completed_missions):
                raise ShopTransitionError(
                    f'Shop mission {code} is already completed'
                )
            if run.mission_committed and run.selected_mission_code != code:
                raise ShopTransitionError(
                    'Current Shop stage is committed to mission '
                    f'{run.selected_mission_code}'
                )
            mission = self._shop_mission(code)
            if not mission or not mission.get('scenario'):
                raise ShopTransitionError(
                    f'Shop mission data is missing for {code}'
                )
            committed = self.shop_service.commit_mission(code)
        except ShopTransitionError as exc:
            self._set_shop_message(exc, error=True)
            messagebox.showwarning('Cannot Launch Shop Mission', str(exc), parent=self)
            self.refresh_shop_mode()
            return

        self._shop_launch_run = committed
        self._shop_launch_victory_key = None
        self._shop_launch_mission_pool = tuple(
            self._shop_run_mission_pool(committed)
        )
        self.shop_run = committed
        self.save_current_launcher_config()
        self._set_shop_message(
            f'Launching committed Shop mission {code}. '
            'Other offers and purchases are now locked.'
            + (
                f' Mission effect: {modifier.title} — '
                f'{modifier.description}'
                if (
                    modifier := self._active_shop_mission_modifier(committed)
                ) is not None
                else ''
            )
        )
        self.refresh_shop_mode()
        self.launch_mission_async(
            mission,
            launch_note=(
                f'Shop Mode stage {committed.stage}/{committed.run_length}; '
                f'{committed.run_coins} Ore before mission.'
            ),
        )

    def mission_checks(self, code):
        if not self.shop_launch_active():
            return super().mission_checks(code)
        code = str(code or '').upper()
        run = self.shop_repository.load_run() or self._shop_launch_run
        if code != str(run.selected_mission_code or '').upper():
            return []
        return [{
            'id': 'victory',
            'name': 'Mission Victory',
            'description': 'Win the committed Shop mission.',
            'rewards': [],
            'unlocked': self.is_mission_complete(code),
        }]

    def is_mission_complete(self, code):
        if not self.shop_launch_active():
            return super().is_mission_complete(code)
        run = self.shop_repository.load_run() or self._shop_launch_run
        code = str(code or '').upper()
        key = getattr(self, '_shop_launch_victory_key', None)
        if key is not None:
            return (key in run.rewarded_victories and
                    key.endswith(f':{code}:victory'))
        return f'{run.run_id}:{run.stage}:{code}:victory' in run.rewarded_victories

    def unlock_mission_check(self, code, check_id, source, *, started_at=None):
        if not self.shop_launch_active():
            return super().unlock_mission_check(code, check_id, source, started_at=started_at)
        code = str(code or '').upper()
        if check_id == 'defeat':
            return self.record_failed_mission_attempt(code, 'Verified in-game defeat')
        if check_id != 'victory':
            return False
        if self.shop_mission_interruption_reason():
            return False  # A desync can emit misleading native winner/loser rows.
        run = self.shop_repository.load_run()
        if (
            run is None
            or run.run_id != self._shop_launch_run.run_id
            or run.status is not RunStatus.ACTIVE
            or not run.mission_committed
            or run.selected_mission_code != code
        ):
            return False
        try:
            next_offers = ()
            if run.endless or run.stage < run.run_length:
                next_offers = generate_mission_offers(
                    self._shop_launch_mission_pool,
                    run_seed=run.seed,
                    classic_order=run.reward_settings.get('classic_mission_order', ()),
                    stage=run.stage + 1,
                    run_length=run.run_length + (1 if run.endless else 0),
                    completed_codes=run.completed_missions + (code,),
                    repeat_completed=run.allow_repeats,
                    unrestricted=run.allow_repeats,
                    offer_count=modifier_mission_offer_count(run.modifiers),
                )
            transition = self.shop_service.record_victory(
                code, next_offers=next_offers, mission=self._shop_mission(code),
                record_coop_result=(
                    self.coop_mode_var.get()
                    and getattr(self, '_coop_active_game_role', '') == 'host'
                ),
            )
        except (ShopTransitionError, ValueError) as exc:
            self._set_shop_message(exc, error=True)
            return False
        if not transition.changed:
            return False
        self._shop_launch_run = transition.run
        self._shop_launch_victory_key = transition.victory_key
        self.shop_profile = transition.profile
        self.shop_run = transition.run
        self.show_shop_victory_result(source, code, run, transition)
        self.record_archipelago_shop_victory(run.stage, transition)
        lobby = getattr(self, '_coop_lobby', None)
        if self.coop_mode_var.get() and lobby and lobby.connected and lobby.role == 'host':
            try:
                lobby.send({'type': 'shop_victory', 'seed': run.seed,
                            'stage': run.stage, 'code': code})
                if transition.run.status is RunStatus.ACTIVE:
                    self.coop_publish_shop_stage()
            except OSError as exc:
                self._set_shop_message(f'Co-op Shop victory sync failed: {exc}', error=True)
        self.refresh_shop_mode()
        return True

    def begin_shop_mission_interruption_watch(self):
        """Snapshot engine diagnostics before this attempt's process is spawned."""
        if self.shop_launch_active():
            from randomizer.core.game_interruption import GameInterruptionWatch
            self._shop_interruption_watch = GameInterruptionWatch(GAME_ROOT, DEBUG_LOG)
        return getattr(self, '_shop_interruption_watch', None)

    def shop_mission_interruption_reason(self):
        watch = getattr(self, '_shop_interruption_watch', None)
        return watch.poll() if watch is not None else ''

    def recover_idle_shop_mission(self):
        """Recover a persisted commitment after launcher/preparation interruption."""
        process = getattr(self, 'active_game_process', None)
        if (self.shop_launch_active() or (process and process.poll() is None)
                or getattr(self, '_coop_games_running', None)
                or getattr(self, '_coop_pending_launch', None)
                or getattr(self, '_coop_busy', False)
                or getattr(self, '_coop_building_map', False)):
            return
        guest = getattr(self, 'coop_guest_connected', lambda: False)()
        if guest:
            return  # A connected guest follows the host's durable result.
        run = self.shop_repository.load_run()
        if run is not None and run.status is RunStatus.ACTIVE and run.mission_committed:
            self.shop_run = self.shop_service.interrupt_mission(
                run.selected_mission_code, run_id=run.run_id, stage=run.stage,
            )

    def record_interrupted_mission_attempt(self, code, source):
        """Keep an unverified Shop outcome retryable without rewards or penalties."""
        if not self.shop_launch_active():
            return False
        if self.coop_mode_var.get() and self.coop_guest_connected():
            return False
        launch = self._shop_launch_run
        run = self.shop_repository.load_run()
        if (run is None or run.run_id != launch.run_id or run.stage != launch.stage
                or run.status is not RunStatus.ACTIVE or not run.mission_committed
                or run.selected_mission_code != str(code or '').upper()):
            return False
        self.shop_run = self.shop_service.interrupt_mission(
            code, run_id=launch.run_id, stage=launch.stage,
        )
        self._set_shop_message(
            f'{source}. Shop run preserved. Retry this mission or choose '
            'another original offer; no currency or Emergency Revival was spent.'
        )
        self.append_log(f'Shop mission {code} interrupted: {source}. Run preserved.')
        self.coop_publish_shop_stage()
        return True

    def record_failed_mission_attempt(self, code, source):
        if not self.shop_launch_active():
            return super().record_failed_mission_attempt(code, source)
        reason = self.shop_mission_interruption_reason()
        if reason:
            self._set_shop_message(f'{reason}. Shop run preserved; close the game to retry.')
            return False
        code = str(code or '').upper()
        run = self.shop_repository.load_run()
        if (
            run is None
            or run.run_id != self._shop_launch_run.run_id
            or run.stage != self._shop_launch_run.stage
            or run.status is not RunStatus.ACTIVE
            or not run.mission_committed
            or run.selected_mission_code != code
            or (not run.allow_repeats and code in set(run.completed_missions))
        ):
            return False
        try:
            revival_definition = self.shop_config.permanent_upgrades[
                'emergency_revival'
            ]
            revival_capacity = (
                0
                if modifier_effects(run.modifiers)['disable_revivals']
                else self.shop_profile.upgrade_level('emergency_revival')
                * int(revival_definition.effects['revivals_per_run'])
            )
            revival_override = getattr(self, '_coop_host_revival', None)
            if revival_override is not None:
                revival_capacity = (
                    run.emergency_revivals_used + 1 if revival_override else 0
                )
            revival_offers = ()
            if run.emergency_revivals_used < revival_capacity:
                revival_offers = generate_mission_offers(
                    self._shop_launch_mission_pool,
                    run_seed=run.seed,
                    classic_order=run.reward_settings.get('classic_mission_order', ()),
                    stage=run.stage,
                    run_length=run.run_length,
                    completed_codes=(run.completed_missions if run.reward_settings.get('classic_mission_order')
                                     else run.completed_missions + (code,)),
                    repeat_completed=run.allow_repeats,
                    unrestricted=run.allow_repeats,
                    reroll_count=(
                        run.rerolls_used + run.emergency_revivals_used + 101
                    ),
                    previous_offer_codes=(
                        offer.mission_code for offer in run.mission_offers
                    ),
                    offer_count=modifier_mission_offer_count(run.modifiers),
                )
            transition = self.shop_service.record_failure(
                code, revival_offers=revival_offers,
                revival_override=revival_override,
                record_coop_result=(
                    self.coop_mode_var.get()
                    and getattr(self, '_coop_active_game_role', '') == 'host'
                ),
            )
        except ShopTransitionError as exc:
            self._set_shop_message(exc, error=True)
            return False
        if not transition.changed:
            return False
        self._shop_launch_run = transition.run
        if transition.profile is not None:
            self.shop_profile = transition.profile
        self.shop_run = transition.run
        self.show_shop_failure_result(source, code, transition)
        lobby = getattr(self, '_coop_lobby', None)
        if self.coop_mode_var.get() and lobby and lobby.connected and lobby.role == 'host':
            try:
                lobby.send({'type': 'shop_failure', 'seed': run.seed,
                            'stage': run.stage, 'code': code,
                            'revived': transition.revived,
                            'session_token': self._coop_active_game_token})
                if transition.revived:
                    self.coop_publish_shop_stage()
            except OSError as exc:
                self._set_shop_message(f'Co-op Shop failure sync failed: {exc}', error=True)
        self.refresh_shop_mode()
        return True

    def finish_progression_launch_context(self):
        if not self.shop_launch_active():
            return
        attempt = getattr(self, '_coop_shop_attempt', None)
        lobby = getattr(self, '_coop_lobby', None)
        if (attempt and (attempt['launched'] or attempt['local'] is not None) and not attempt['settled']
                and lobby and lobby.connected):
            return  # Keep purchases/mission changes locked until both players finish.
        self.record_interrupted_mission_attempt(
            self._shop_launch_run.selected_mission_code,
            'Mission ended without a verified result',
        )
        self._shop_launch_run = None
        self._shop_launch_victory_key = None
        self._shop_launch_mission_pool = ()
        self._shop_interruption_watch = None
        if hasattr(self, 'shop_stage_var'):
            self.refresh_shop_mode()

    def on_debug_mark_complete(self):
        if not self.shop_mode_selected():
            return super().on_debug_mark_complete()
        if self.coop_mode_var.get() and self.coop_guest_connected():
            messagebox.showwarning(
                'Co-op Shop', 'Only host can record a co-op Shop victory.', parent=self
            )
            return
        self.shop_profile, run = self.shop_repository.load()
        if run is None or run.status is not RunStatus.ACTIVE:
            messagebox.showwarning('Shop Mode', 'No active Shop run.', parent=self)
            return
        code = str(run.selected_mission_code or '').upper()
        if not run.mission_committed:
            code = self.shop_debug_mission_codes.get(
                self.shop_debug_mission_var.get(),
                '',
            )
        if not code:
            messagebox.showwarning(
                'Shop Mode',
                'Choose a current Shop mission beside the developer button.',
                parent=self,
            )
            return
        try:
            if not run.mission_committed:
                run = self.shop_service.select_mission(code)
            run = self.shop_service.commit_mission(code)
            self._shop_launch_run = run
            self._shop_launch_mission_pool = tuple(
                self._shop_run_mission_pool(run)
            )
            self.unlock_mission_check(code, 'victory', 'Debug override')
        except ShopTransitionError as exc:
            self._set_shop_message(exc, error=True)
            messagebox.showwarning(
                'Cannot Complete Shop Mission', str(exc), parent=self
            )
        finally:
            self.finish_progression_launch_context()

    def _selected_loadout_reward_ids(self, reward_type=ShopRewardType.UNIT_ACCESS):
        """Separate unit slots from the freely selectable permanent powers."""
        return tuple(sorted(
            reward_id for reward_id in self._shop_pending_loadout_selection
            for entry in [self._shop_entry_by_reward_id.get(reward_id)]
            if entry is not None and entry.reward_type is reward_type
        ))

    def _maximum_shop_loadout(self):
        definition = self.shop_config.permanent_upgrades['expanded_loadout']
        return (
            self.shop_config.max_selected_permanent_units
            + self.shop_profile.upgrade_level('expanded_loadout')
            * int(definition.effects['slots_per_level'])
        )

    def _shop_modifier_toggled(self, modifier_id):
        if modifier_id == 'faction_roulette':
            variable = self.shop_modifier_vars[modifier_id]
            if (
                variable.get()
                and self.shop_campaign_filter() != 'All Campaigns'
            ):
                variable.set(False)
                messagebox.showwarning(
                    'Faction Roulette Unavailable',
                    'Choose All Factions before enabling Faction Roulette.',
                    parent=self,
                )
            self._refresh_shop_setup()
            return
        if modifier_id != 'low_tech_war':
            return
        if not self.shop_modifier_vars[modifier_id].get():
            self._refresh_shop_setup()
            return
        incompatible = []
        for reward_id in tuple(self._shop_pending_loadout_selection):
            reward = canonical_reward_for_id(reward_id)
            entry = self._shop_entry_by_reward_id.get(reward_id)
            if entry is not None and not modifier_allows_loadout_entry(
                entry, reward, ('low_tech_war',)
            ):
                incompatible.append(reward_id)
        self._shop_pending_loadout_selection.difference_update(incompatible)
        self._shop_loadout_selection_initialized = True
        self._refresh_shop_setup()
        if incompatible:
            names = ', '.join(
                reward_display_name(canonical_reward_for_id(reward_id))
                for reward_id in incompatible
            )
            messagebox.showwarning(
                'Low-Tech War Loadout',
                'Low-Tech War cannot use Tier 3 units from the permanent '
                'starting loadout. Removed: '
                + names,
                parent=self,
            )

    def toggle_shop_setup_reward(self, reward_id, *, refresh=True):
        if (
            self.shop_run is not None
            and self.shop_run.status is RunStatus.ACTIVE
        ):
            return False
        if reward_id not in self._shop_setup_eligible_reward_ids:
            return False
        if reward_id in self._shop_pending_loadout_selection:
            self._shop_pending_loadout_selection.remove(reward_id)
        elif (
            self._shop_entry_by_reward_id[reward_id].reward_type
            is ShopRewardType.UNIT_ACCESS
            and len(self._selected_loadout_reward_ids())
            >= self._maximum_shop_loadout()
        ):
            self._set_shop_message(
                f'Starting loadout allows up to '
                f'{self._maximum_shop_loadout()} extra units.',
                error=True,
            )
            return False
        else:
            self._shop_pending_loadout_selection.add(reward_id)
        self._shop_loadout_selection_initialized = True
        if refresh:
            self._refresh_shop_setup()
        return True

    def shop_reward_settings_for_new_run(self):
        """Keep Shop defaults and apply room Advanced exclusions."""
        settings = dict(self.current_reward_settings())
        room_settings = self._shop_archipelago_reward_settings()
        settings.update({
            'randomize_unit_access': True,
            'start_with_tier_one_units': True,
            'start_with_tier_one_defenses': True,
            'starting_reward_count': 0,
            'starting_unlock_rewards': [],
            'include_defensive_buildings': True,
            'include_special_buildings': True,
            'include_special_rewards': True,
            'unlimited_hero_units': False,
            'unlimited_buildings': False,
            'share_chaos_role_buffs': False,
            'buff_allied_helpers': bool(self.buff_allied_helpers_var.get()),
            'failure_assistance': False,
            'include_buff_rewards': True,
            'include_superweapon_rewards': True,
            'include_secondary_superweapon_rewards': True,
            'include_aid_power_rewards': True,
            'include_power_buff_rewards': True,
            'enabled_reward_types': [
                'access', 'buff', 'superweapon',
                'secondary_superweapon', 'aid_power', 'power_buff',
            ],
            'enabled_buff_types': [
                definition['id'] for definition in BUFF_TYPES
            ],
            'enabled_power_buff_types': [
                definition['id'] for definition in POWER_BUFF_TYPES
            ],
            'excluded_unit_access_ids': room_settings.get('excluded_unit_access_ids', []),
            'excluded_superweapon_ids': room_settings.get('excluded_superweapon_ids', []),
            'excluded_unit_buff_types': room_settings.get('excluded_unit_buff_types', {}),
            'excluded_power_buff_types': room_settings.get('excluded_power_buff_types', {}),
        })
        enemy_scaling = dict(settings.get('enemy_scaling') or {})
        enemy_scaling['maximum_total_buffs'] = 0
        settings['enemy_scaling'] = enemy_scaling
        return settings

    def start_shop_endless(self):
        if self.shop_run and self.shop_run.reward_settings.get('classic_mission_order'):
            self._set_shop_message('Classic campaign complete. Start a new run to play again.')
            return
        if getattr(self, '_coop_lobby', None):
            self._set_shop_message('Disconnect both players, start matching Endless runs, then reconnect.')
            return
        run = self.shop_run
        if (run is None or run.status is not RunStatus.COMPLETED or
                run.ap_identity or self.archipelago_run_active() or
                self.shop_launch_active()):
            return
        pool = self._shop_run_mission_pool(run)
        offers = generate_mission_offers(
            pool, run_seed=run.seed, stage=run.stage + 1,
            run_length=run.run_length + 1, repeat_completed=True,
            unrestricted=True,
            offer_count=modifier_mission_offer_count(run.modifiers),
        )
        if len(offers) != modifier_mission_offer_count(run.modifiers):
            messagebox.showerror('Endless Mode',
                                 'At least three eligible missions are required.',
                                 parent=self)
            return
        self.shop_run = replace(
            run, status=RunStatus.ACTIVE, stage=run.stage + 1,
            run_length=run.run_length + 1, endless=True,
            allow_repeats=True, mission_offers=offers,
            selected_mission_code=None, mission_committed=False,
        )
        self.shop_repository.save_run(self.shop_run)
        self.refresh_shop_mode()

    def start_shop_run(self):
        if getattr(self, '_coop_lobby', None):
            self._set_shop_message('Disconnect co-op before starting a new Shop run.')
            return
        if not self.missions:
            messagebox.showwarning(
                'Shop Mode', 'Mission data is still loading.', parent=self
            )
            return
        if self.shop_run is not None and self.shop_run.status is RunStatus.ACTIVE:
            messagebox.showwarning(
                'Shop Mode',
                'The current Shop run must finish or fail before a new run.',
                parent=self,
            )
            return
        if not self._shop_loadout_selection_initialized:
            self._refresh_shop_setup()
        if not self.config.get('shop_mode_rules_acknowledged', False):
            if not messagebox.askokcancel(
                'Shop Mode Rules',
                f'This Shop run contains {self.next_shop_run_length()} stages. '
                'At each stage, choose one mission. That selected mission gets '
                'one attempt.\n\nDo not save, load, or restart a mission. Any '
                'of these actions or a verified defeat '
                'counts as a failed mission and can end the run. An Emergency '
                'Revival keeps the run alive by repeating the same stage with '
                'new mission choices.\n\n'
                'Crashes, desyncs, and exits without a verified result preserve the '
            'run and original mission choices without spending a revival.\n\n'
            'Select OK only when you are ready to begin.',
                icon='warning',
                parent=self,
            ):
                return
            self.config['shop_mode_rules_acknowledged'] = True
            save_config(self.config)
        requested_seed = self.seed_var.get().strip()
        seed = requested_seed or uuid.uuid4().hex[:16].upper()
        salvaged_ore = self.shop_profile.salvaged_run_coins
        # Only a seed typed by the player is an instruction to reuse it.
        # Automatically generated run IDs must not remain in the input field.
        if not requested_seed:
            self.seed_var.set('')
        settings = self.shop_reward_settings_for_new_run()
        modifiers = tuple(
            modifier_id for modifier_id, variable in self.shop_modifier_vars.items()
            if variable.get()
        )
        if self.coop_mode_var.get():
            from randomizer.coop.shop_loadout import validate_shop_modifiers
            try:
                validate_shop_modifiers(modifiers)
            except ValueError as exc:
                self._set_shop_message(exc, error=True)
                return
        effects = modifier_effects(modifiers)
        faction_filter = self.shop_campaign_filter()
        if not modifier_allows_faction_pool(modifiers, faction_filter):
            messagebox.showwarning(
                'Faction Roulette Unavailable',
                'Faction Roulette requires the All Factions Shop pool.',
                parent=self,
            )
            return
        settings['shop_faction_filter'] = faction_filter
        settings['disable_permanent_unit_buffs'] = (
            self.shop_permanent_units_without_buffs_var.get()
        )
        self.config['shop_permanent_units_without_buffs'] = (
            self.shop_permanent_units_without_buffs_var.get()
        )
        previous_context = self.__dict__.get('_seed_generation_context')
        self._seed_generation_context = {
            'campaign_filter': faction_filter,
            'reward_mode': SHOP_REWARD_MODE,
        }
        try:
            starting_unit_markers = self.starting_tier_one_unit_ids_for_seed(
                seed, settings
            )
            starting_defense_markers = self.starting_tier_one_defense_ids_for_seed(
                settings, seed=seed
            )
        finally:
            self._seed_generation_context = previous_context
        starting_units = shop_starter_unit_ids(
            seed=seed,
            starting_unit_ids=starting_unit_markers,
            faction_filter=faction_filter,
            excluded_unit_ids=settings.get('excluded_unit_access_ids', ()),
        )
        if effects['starter_unit_count_flat'] == -2:
            starting_units = elite_force_starter_unit_ids(
                seed=seed,
                starting_unit_ids=starting_units,
            )
        starting_defenses = shop_starter_defense_ids(
            seed=seed,
            starting_defense_ids=starting_defense_markers,
            faction_filter=faction_filter,
            excluded_unit_ids=settings.get('excluded_unit_access_ids', ()),
        )
        starter_tech_ids = set(starting_units)
        starter_tech_ids.update(starting_defenses)
        ap_identity, ap_reward_ids = self.archipelago_shop_context()
        maximum_extra_units = self._maximum_shop_loadout()
        permanent_entitlements = set(self.shop_profile.permanent_unit_unlocks)
        selected = tuple(
            reward_id for reward_id in self._selected_loadout_reward_ids()
            if reward_id in permanent_entitlements
        )
        permanent_powers = tuple(
            reward_id for reward_id in self._selected_loadout_reward_ids(
                ShopRewardType.POWER_ACCESS
            )
            if reward_id in self.shop_profile.permanent_power_unlocks
            for entry in [self._shop_entry_by_reward_id.get(reward_id)]
            if entry is not None and self._shop_entry_available(entry)
        )
        active_unit_rewards = (
            *selected,
            *ap_unit_entitlement_ids(ap_reward_ids),
        )
        permanent_buffs = permanent_buff_snapshot(
            self.shop_profile,
            selected_unit_reward_ids=active_unit_rewards,
            permanent_power_reward_ids=permanent_powers,
            starter_tech_ids=starter_tech_ids,
        )
        if settings['disable_permanent_unit_buffs']:
            permanent_buffs = tuple(
                item for item in permanent_buffs
                if self._shop_entry_by_reward_id[item.reward_id].reward_type
                is not ShopRewardType.UNIT_BUFF
            )
        try:
            mission_pool = self._shop_run_mission_pool()
            classic_order = self.classic_shop_order(mission_pool, modifiers)
            if classic_order:
                settings['classic_mission_order'] = list(classic_order)
            run_config = (replace(self.shop_config, run_length=len(classic_order))
                          if classic_order else self.shop_config)
            if not classic_order and len(mission_pool) < self.shop_config.run_length:
                raise ShopTransitionError(
                    f'Shop Mode needs at least {self.shop_config.run_length} '
                    'eligible missions under current filters'
                )
            repeat_missions = bool(
                (self.excluded_coop_mission_codes if self.coop_mode_var.get()
                 else self.excluded_mission_codes)
                and self.archipelago_shop_slot_settings() is None
            )
            offers = generate_mission_offers(
                mission_pool,
                run_seed=seed,
                classic_order=classic_order,
                stage=1,
                unrestricted=repeat_missions,
                offer_count=modifier_mission_offer_count(modifiers),
            )
            expected_offer_count = modifier_mission_offer_count(modifiers)
            if len(offers) != (1 if classic_order else expected_offer_count):
                raise ShopTransitionError(
                    'Shop Mode needs at least '
                    f'{expected_offer_count} eligible Act 1 '
                    'missions for its protected opening'
                )
            self.shop_service.start_run(
                config=run_config,
                run_id=uuid.uuid4().hex,
                seed=seed,
                mission_offers=offers,
                campaign_filter='All Campaigns',
                reward_mode=SHOP_REWARD_MODE,
                reward_settings=settings,
                eligible_mission_codes=(
                    mission.get('code') for mission in mission_pool
                ),
                allow_repeats=False if classic_order else repeat_missions,
                starter_tech_ids=starter_tech_ids,
                starting_unit_ids=starting_units,
                starting_defense_ids=starting_defenses,
                selected_reward_ids=selected,
                permanent_power_reward_ids=permanent_powers,
                permanent_entitlement_ids=(
                    self.shop_profile.permanent_unit_unlocks
                ),
                permanent_power_entitlement_ids=(
                    self.shop_profile.permanent_power_unlocks
                ),
                permanent_buffs=permanent_buffs,
                maximum_extra_units=maximum_extra_units,
                ap_entitlement_ids=ap_reward_ids,
                ap_identity=ap_identity,
                modifiers=modifiers,
            )
            self.save_current_launcher_config()
        except (ShopTransitionError, ValueError) as exc:
            self._set_shop_message(exc, error=True)
            messagebox.showerror('Shop Run Failed', str(exc), parent=self)
        else:
            self._set_shop_message(
                f'Started Shop run with seed {seed}.'
                + (
                    f' Recovery Salvage added {salvaged_ore} Ore.'
                    if salvaged_ore else ''
                )
            )
            self.shop_panels.select(0)
            self.sync_shop_workspace()
            self.workspace_tabs.select(self.shop_tab)
        self.refresh_shop_mode()

    def buy_selected_shop_reward(self, _event=None, *, buy_max=False):
        selected = self.shop_catalogue_tree.selection()
        if not selected:
            return
        reward_id = self._shop_catalogue_rows.get(selected[0])
        if not reward_id:
            return
        self._buy_shop_reward(reward_id, buy_max=buy_max)

    def _buy_shop_reward(self, reward_id, *, buy_max=False):
        if self.shop_launch_active():
            self._set_shop_message('Wait for current mission process to close.')
            return
        try:
            validation = self.shop_service.purchase_run_reward(
                reward_id, buy_max=buy_max
            )
        except ShopTransitionError as exc:
            self._set_shop_message(exc, error=True)
        else:
            if validation.allowed:
                focus_key = (
                    '_shop_loadout_upgrade_focus_reward_id'
                    if self.__dict__.get('_shop_loadout_upgrade_target')
                    and self.shop_panels.select() == str(self.shop_loadout_panel)
                    else '_shop_focus_reward_id'
                )
                self.__dict__[focus_key] = reward_id
                self._set_shop_message(
                    f'Purchased {validation.quantity} stacks of '
                    f'{reward_id} for {validation.cost} Ore.'
                    if buy_max else
                    f'Purchased {reward_id} with a Free Buff Token.'
                    if validation.cost == 0 else
                    f'Purchased {reward_id} for {validation.cost} Ore.'
                )
            else:
                self._set_shop_message(
                    f'Purchase failed: {validation.result.value.replace("_", " ")}.',
                    error=True,
                )
        self.refresh_shop_mode()

    def _refresh_shop_loadout(self):
        self.cancel_shop_search_refresh('loadout')
        tree = self.shop_loadout_tree
        tree_rows = []
        self._shop_current_loadout_targets = {}
        self._shop_loadout_details = {}
        run = self.shop_run
        if run is None:
            self._sync_shop_tree_rows(tree, tree_rows)
            self._rebuild_shop_loadout_upgrade_buttons()
            self.shop_loadout_upgrade_button.configure(state='disabled')
            return
        records = {}

        def add_access(source, item, *, raw_unit=False, archipelago=False):
            entry = self._shop_entry_by_reward_id.get(item)
            if entry is not None and entry.reward_type not in {
                ShopRewardType.UNIT_ACCESS,
                ShopRewardType.POWER_ACCESS,
            }:
                return
            is_power = bool(
                entry is not None
                and entry.reward_type is ShopRewardType.POWER_ACCESS
            )
            target_id = (
                entry.target_id if entry is not None
                else str(item).upper() if raw_unit else ''
            )
            if not target_id:
                return
            key = (is_power, target_id)
            record = records.setdefault(key, {
                'sources': [],
                'item': item,
                'target_id': target_id,
                'is_power': is_power,
                'buffs': [],
                'archipelago_item': False,
            })
            if source not in record['sources']:
                record['sources'].append(source)
            record['archipelago_item'] |= bool(archipelago)

        for unit_id in active_shop_starter_unit_ids(run):
            add_access('Tier 1 Starter', unit_id, raw_unit=True)
        for unit_id in active_shop_starter_defense_ids(run):
            add_access('Tier 1 Defense', unit_id, raw_unit=True)
        for unit_id in sorted(shop_always_available_unit_ids()):
            add_access('Always Available', unit_id, raw_unit=True)
        ap_units = set(ap_unit_entitlement_ids(run.ap_entitlements_snapshot))
        local_units = set(self.shop_profile.permanent_unit_unlocks)
        for reward_id in run.selected_permanent_units:
            if reward_id in ap_units and reward_id not in local_units:
                source = 'AP Selected Extra'
            elif reward_id in ap_units:
                source = 'Permanent / AP Selected'
            else:
                source = 'Permanent Selected'
            add_access(source, reward_id, archipelago=reward_id in ap_units)
        for reward_id in run.random_starting_unit_unlocks:
            entry = self._shop_entry_by_reward_id.get(reward_id)
            tier = str(getattr(entry, 'tier', '') or '').replace('_', ' ').title()
            add_access(f'Random {tier} Unlock', reward_id)
        for reward_id in run.permanent_power_unlocks_snapshot:
            add_access('Permanent Power', reward_id)
        ap_rewards = tuple(ap_automatic_reward_ids(
            run.ap_entitlements_snapshot
        ))
        for reward_id in ap_rewards:
            add_access('AP Received', reward_id, archipelago=True)
        for item in run.run_purchases:
            add_access('Purchased This Run', item.reward_id)

        buff_items = [
            ('Permanent', item.reward_id, item.stacks)
            for item in active_shop_permanent_buffs(run)
        ] + [
            ('This Run', item.reward_id, item.stacks)
            for item in run.run_buffs
        ] + [
            ('Starting Draft', item.reward_id, item.stacks)
            for item in run.starting_draft_buffs
        ] + [
            ('AP Received', reward_id, 1)
            for reward_id in ap_rewards
            if (
                (entry := self._shop_entry_by_reward_id.get(reward_id))
                is not None
                and entry.reward_type in {
                    ShopRewardType.UNIT_BUFF,
                    ShopRewardType.POWER_BUFF,
                }
            )
        ]
        for source, reward_id, stacks in buff_items:
            entry = self._shop_entry_by_reward_id.get(reward_id)
            if entry is None:
                continue
            is_power = entry.reward_type is ShopRewardType.POWER_BUFF
            key = (is_power, entry.target_id)
            record = records.get(key)
            if record is None:
                record = records.setdefault(key, {
                    'sources': ['Buff entitlement'],
                    'item': entry.target_id,
                    'target_id': entry.target_id,
                    'is_power': is_power,
                    'buffs': [],
                    'archipelago_item': False,
                })
            record['buffs'].append((source, reward_id, int(stacks)))
            if source == 'AP Received':
                record['archipelago_item'] = True

        display_rewards = active_shop_rewards(run)
        rewards_by_unit, global_rewards = self._shop_rewards_by_unit(display_rewards)
        for record in records.values():
            if record['is_power']:
                continue
            inherited = Counter(
                reward['name'] for reward in inherited_unit_buff_rewards(
                    global_rewards, record['target_id'],
                )
            )
            record['buffs'].extend(
                ('Army-wide', reward_id, stacks)
                for reward_id, stacks in inherited.items()
            )

        rows = sorted(
            records.values(),
            key=lambda item: (
                item['is_power'],
                str(item['item']).casefold(),
            ),
        )
        term = self.shop_loadout_search_var.get().strip().casefold()
        visible = []
        for record in rows:
            buff_lines = []
            combined = {}
            for source, reward_id, stacks in record['buffs']:
                item = combined.setdefault(reward_id, {'stacks': 0, 'sources': []})
                item['stacks'] += stacks
                item['sources'].append(f'{source} ×{stacks}')
            counts = unit_buff_counts(
                (*rewards_by_unit.get(record['target_id'], ()), *global_rewards),
                record['target_id'],
            )
            for reward_id, item in combined.items():
                reward = canonical_reward_for_id(reward_id)
                effects = buff_effect_lines(
                    reward, count=item['stacks'], buff_counts=counts,
                )
                effect = '; '.join(effects) or reward_display_name(reward)
                buff_lines.append(f'{" + ".join(item["sources"])}: {effect}')
            record['buff_lines'] = buff_lines
            haystack = ' '.join((
                *record['sources'],
                str(record['item']),
                record['target_id'],
                *buff_lines,
            )).casefold()
            if not term or term in haystack:
                visible.append(record)
        cameo_images = self._prepare_shop_unit_cameos(
            record['item'] for record in visible
            if not record['archipelago_item']
        )
        unit_buff_targets = {entry.target_id for entry in self._shop_buff_entries}
        power_buff_targets = {
            entry.target_id for entry in self._shop_power_buff_entries
        }
        for record in visible:
            iid = f'current-loadout-{int(record["is_power"])}-{record["target_id"]}'
            target_id = record['target_id']
            is_power = record['is_power']
            has_upgrades = target_id in (
                power_buff_targets if is_power else unit_buff_targets
            )
            if has_upgrades:
                self._shop_current_loadout_targets[iid] = (
                    target_id, is_power
                )
            item = record['item']
            item_label = (
                str(item)
                if is_power or item in self._shop_entry_by_reward_id
                else f'{unit_display_label(target_id)} [{target_id}]'
            )
            total_stacks = sum(
                stacks for _source, _reward, stacks in record['buffs']
            )
            buff_summary = (
                f'{len(record["buffs"])} effects / {total_stacks} stacks'
                if record['buffs'] else 'No buffs'
            )
            options = {
                'values': (
                    ' + '.join(record['sources']),
                    item_label,
                    buff_summary,
                    '' if has_upgrades else '—',
                ),
            }
            cameo = (
                self._shop_archipelago_cameo()
                if record['archipelago_item']
                else cameo_images.get(item)
            )
            if cameo is not None:
                options['image'] = cameo
            tree_rows.append((iid, options))
            details = [
                item_label,
                'Source: ' + ' + '.join(record['sources']),
                'Active for current run.',
                '',
                'Attached buffs:',
            ]
            details.extend(record['buff_lines'] or ('None',))
            self._shop_loadout_details[iid] = '\n'.join(details)
        self._sync_shop_tree_rows(tree, tree_rows)
        self._rebuild_shop_loadout_upgrade_buttons()
        unit_upgrade_count = len({
            target for target, is_power
            in self._shop_current_loadout_targets.values()
            if not is_power
        })
        self.shop_loadout_upgrade_button.configure(
            state='normal' if unit_upgrade_count else 'disabled',
            text=(
                f'Browse Owned Unit Upgrades '
                f'({unit_upgrade_count})'
            ),
        )

    def _refresh_shop_setup(self):
        self.cancel_shop_search_refresh('setup')
        maximum_loadout = self._maximum_shop_loadout()
        ap_identity, ap_reward_ids = self.archipelago_shop_context()
        local_owned = set(self.shop_profile.permanent_unit_unlocks)
        local_owned.update(self.shop_profile.permanent_power_unlocks)
        ap_owned = {
            reward_id for reward_id in ap_automatic_reward_ids(ap_reward_ids)
            for entry in [self._shop_entry_by_reward_id.get(reward_id)]
            if entry is not None and entry.reward_type in {
                ShopRewardType.UNIT_ACCESS, ShopRewardType.POWER_ACCESS,
            }
        }
        active_run = bool(
            self.shop_run is not None
            and self.shop_run.status is RunStatus.ACTIVE
        )
        loadout_modifiers = (
            self.shop_run.modifiers
            if active_run
            else tuple(
                modifier_id
                for modifier_id, variable in self.shop_modifier_vars.items()
                if variable.get()
            )
        )
        eligible_local_owned = {
            reward_id for reward_id in local_owned
            for reward in [canonical_reward_for_id(reward_id)]
            for entry in [self._shop_entry_by_reward_id.get(reward_id)]
            if entry is not None
            and modifier_allows_loadout_entry(
                entry, reward, loadout_modifiers
            )
        }
        owned = local_owned | (ap_owned if active_run else set())
        if active_run:
            selected = set(self.shop_run.selected_permanent_units)
            selected.update(self.shop_run.permanent_power_unlocks_snapshot)
            self._shop_pending_loadout_selection = (
                selected & eligible_local_owned
            )
        else:
            if not self._shop_loadout_selection_initialized:
                self._shop_pending_loadout_selection = (
                    set(self.shop_run.selected_permanent_units)
                    | set(self.shop_run.permanent_power_unlocks_snapshot)
                    if self.shop_run is not None else set()
                ) & eligible_local_owned
                self._shop_loadout_selection_initialized = True
            self._shop_pending_loadout_selection.intersection_update(
                eligible_local_owned
            )
            selected = set(self._shop_pending_loadout_selection)
        if active_run:
            selected.update(ap_owned)
        self.shop_loadout_help_var.set(
            ('Active run roster. ' if active_run else
             'Click a card to include or exclude it for the next run. ')
            + 'Selected '
            + f'{len(self._selected_loadout_reward_ids())} / {maximum_loadout} '
            f'extra units, '
            f'{len(self._selected_loadout_reward_ids(ShopRewardType.POWER_ACCESS))} '
            'permanent powers. Powers use no unit slots. '
            + (
                'Received AP units and powers are automatic and use no slots. '
                if ap_identity else ''
            )
            + 'Mandatory Tier 1 starters are automatic.'
            + (
                ' Low-Tech War blocks Tier 3 loadout entries.'
                if 'low_tech_war' in loadout_modifiers else ''
            )
            + ' Blue border: Included. Gray card: Excluded. Excluded units remain permanently unlocked.'
            + (' Selection locked during active run.' if active_run else '')
        )
        entries = sorted(
            (
                entry for entry in (
                    *self._shop_unit_entries, *self._shop_power_entries
                )
                if entry.reward_id in owned
                and self._shop_entry_available(entry)
                and (
                    entry.reward_id in ap_owned
                    or modifier_allows_loadout_entry(
                        entry,
                        canonical_reward_for_id(entry.reward_id),
                        loadout_modifiers,
                    )
                )
            ),
            key=lambda entry: entry.reward_id.casefold(),
        )
        cameo_images = self._prepare_shop_unit_cameos(
            entry.reward_id for entry in entries
            if entry.reward_id not in ap_owned
        )
        self._shop_setup_eligible_reward_ids = set(eligible_local_owned)
        showcase_entries = {
            item['id']: item for item in (
                *self.advanced_unit_pool_entries(), *self.advanced_power_pool_entries()
            )
        }
        showcase_order = {target_id: index for index, target_id in enumerate(showcase_entries)}
        roster_items = []
        for entry in entries:
            source_reward_id = entry.reward_id
            source = (
                'Permanent + AP'
                if entry.reward_id in local_owned
                and entry.reward_id in ap_owned
                else 'AP Received'
                if entry.reward_id in ap_owned
                else 'Permanent'
            )
            cameo = (
                self._shop_archipelago_cameo()
                if entry.reward_id in ap_owned
                else cameo_images.get(entry.reward_id)
            )
            showcase_entry = showcase_entries.get(entry.target_id, {})
            reward = canonical_reward_for_id(entry.reward_id)
            roster_items.append({
                'id': source_reward_id,
                'key': entry.reward_id,
                'target_id': entry.target_id,
                'label': showcase_entry.get('label', (
                    unit_display_label(entry.target_id)
                    if entry.reward_type is ShopRewardType.UNIT_ACCESS
                    else reward_display_name(reward)
                )),
                'faction': showcase_entry.get('faction', next(iter(entry.factions), '')),
                'category': (
                    'powers' if entry.reward_type is ShopRewardType.POWER_ACCESS
                    else showcase_entry.get('category', BUFF_TARGETS.get(entry.target_id, {}).get('category', 'units'))
                ),
                'special': bool(showcase_entry.get('special_reward') or reward.get('special_reward')),
                'tier': (
                    'Power' if entry.reward_type is ShopRewardType.POWER_ACCESS
                    else (entry.tier or '').replace('_', ' ').title()
                ),
                'source': source,
                'photo': cameo,
                'included': source_reward_id in selected,
                'locked': source_reward_id not in self._shop_setup_eligible_reward_ids,
                'reason': 'Unavailable under the current roster restrictions.',
            })
        roster_items.sort(key=lambda item: (
            showcase_order.get(item['target_id'], len(showcase_order)), item['label'].casefold(),
        ))
        self.shop_roster_showcase.set_items(roster_items, active_run=active_run)
        if active_run:
            self.shop_permanent_units_without_buffs_var.set(bool(
                self.shop_run.reward_settings.get('disable_permanent_unit_buffs')
            ))
        self.shop_permanent_units_without_buffs_check.configure(
            state='disabled' if active_run else 'normal'
        )
        modifiers_locked = bool(
            self.shop_run is not None
            and self.shop_run.status is RunStatus.ACTIVE
        )
        if modifiers_locked:
            selected_modifiers = set(self.shop_run.modifiers)
            for modifier_id, variable in self.shop_modifier_vars.items():
                variable.set(modifier_id in selected_modifiers)
            enabled_names = [
                self.shop_config.modifiers[item].display_name
                for item in self.shop_run.modifiers
            ]
            self.shop_modifier_status_var.set(
                'Locked for the active run. Enabled now: '
                + (', '.join(enabled_names) if enabled_names else 'none')
                + '. Finish or give up the run to configure the next one.'
            )
        else:
            self.shop_modifier_status_var.set(
                'Optional run-wide tradeoffs. Check any combination before '
                'starting; both benefits and penalties apply for the whole run.'
                + (' Co-op excludes Demolition Charges, Melee Fighters, and One Shot, One Kill.'
                   if self.coop_mode_var.get() else '')
            )
        single_faction = self.shop_campaign_filter() != 'All Campaigns'
        from randomizer.coop.shop_loadout import UNSUPPORTED_SHOP_MODIFIERS
        for modifier_id, button in self.shop_modifier_button_by_id.items():
            unavailable = (
                modifier_id == 'faction_roulette' and single_faction
                or self.coop_mode_var.get() and modifier_id in UNSUPPORTED_SHOP_MODIFIERS
            )
            if unavailable and not modifiers_locked:
                self.shop_modifier_vars[modifier_id].set(False)
            button.configure(
                state='disabled'
                if modifiers_locked or unavailable else 'normal'
            )
        self._refresh_shop_modifier_difficulty()
        self._shop_setup_dirty = False

    def _refresh_shop_modifier_difficulty(self, *_args):
        if not hasattr(self, 'shop_difficulty_var'):
            return
        modifiers = (
            self.shop_run.modifiers
            if self.shop_run is not None
            and self.shop_run.status is RunStatus.ACTIVE
            else tuple(
                modifier_id
                for modifier_id, variable in self.shop_modifier_vars.items()
                if variable.get()
            )
        )
        score = modifier_difficulty(modifiers)
        self.shop_difficulty_var.set(f'Run Difficulty: +{score}')
        if hasattr(self, 'shop_production_restriction_var'):
            run = self.shop_run
            restrictions = stage_production_restrictions(run) if (
                run is not None and run.status is RunStatus.ACTIVE
            ) else ()
            self.shop_production_restriction_var.set(
                ' | '.join(
                    PRODUCTION_RESTRICTION_LABELS[item]
                    for item in restrictions
                ) if restrictions else (
                    'Production roulette: revealed when run starts'
                    if 'you_shall_not_build' in modifiers else ''
                )
            )
        if hasattr(self, 'shop_modifier_difficulty_var'):
            self.shop_modifier_difficulty_var.set(
                f'Run Difficulty +{score}'
            )
        if hasattr(self, 'shop_modifier_victory_bonus_var'):
            modifier_gems_each = (
                self.shop_config.run_completion_modifier_meta_coins
            )
            modifier_gems = (
                len(tuple(dict.fromkeys(modifiers)))
                * modifier_gems_each
            )
            base_gems = self.shop_config.run_completion_meta_coins
            self.shop_modifier_victory_bonus_var.set(
                f'Run victory reward: +{base_gems} base Gems. Modifier '
                f'bonus: +{modifier_gems} Gems (+{modifier_gems_each} each). '
                f'Total: +{base_gems + modifier_gems} Gems. Enabled run '
                'modifiers stay active for the full run.'
            )

    def _refresh_permanent_shop(self):
        self.cancel_shop_search_refresh('permanent')
        active_run = bool(
            self.shop_run is not None
            and self.shop_run.status is RunStatus.ACTIVE
        )
        unit_tree = self.shop_permanent_unit_tree
        unit_tree.delete(*unit_tree.get_children())
        self._shop_permanent_rows = {}
        self._shop_permanent_always_available_rows = {}
        self._shop_permanent_buyable = {}
        term = self.shop_permanent_search_var.get().strip().casefold()
        owned = set(self.shop_profile.permanent_unit_unlocks)
        unit_filter = self.shop_permanent_unit_filter_var.get()
        entries = sorted(
            (
                entry for entry in self._shop_unit_entries
                if (
                    unit_filter == 'All'
                    or (
                        unit_filter == 'Owned'
                        and entry.reward_id in owned
                    )
                    or (
                        unit_filter == 'Not Owned'
                        and entry.reward_id not in owned
                    )
                )
                and (
                    not term or term in (
                        entry.reward_id + ' ' + entry.target_id
                    ).casefold()
                )
            ),
            key=lambda item: item.reward_id.casefold(),
        )
        cameo_images = self._prepare_shop_unit_cameos(
            entry.reward_id for entry in entries
        )
        for index, entry in enumerate(entries):
            iid = f'permanent-{index}'
            price = permanent_unit_price(entry.target_id)
            if entry.reward_id in owned:
                state = 'Owned'
                row_tag = 'owned'
                buyable = False
            elif active_run:
                state = 'Locked: run active'
                row_tag = 'unavailable'
                buyable = False
            elif self.shop_profile.meta_coins < price:
                state = (
                    f'Need {gem_text(price - self.shop_profile.meta_coins)} '
                    'more'
                )
                row_tag = 'unavailable'
                buyable = False
            else:
                state = 'Available'
                row_tag = 'available'
                buyable = True
            options = {
                'iid': iid,
                'tags': (row_tag,),
                'values': (
                    entry.reward_id,
                    (entry.tier or '').replace('_', ' ').title(),
                    state,
                    gem_text(price),
                ),
            }
            cameo = cameo_images.get(entry.reward_id)
            if cameo is not None:
                options['image'] = cameo
            unit_tree.insert('', 'end', **options)
            self._shop_permanent_rows[iid] = entry.reward_id
            self._shop_permanent_buyable[iid] = buyable
        if unit_filter != 'Not Owned':
            for target_id in sorted(shop_always_available_unit_ids()):
                label = unit_display_label(target_id)
                if term and term not in (label + ' ' + target_id).casefold():
                    continue
                iid = f'permanent-core-{target_id}'
                unit_tree.insert(
                    '', 'end', iid=iid, tags=('owned',),
                    values=(label, 'Core', 'Always unlocked', 'No cost'),
                )
                self._shop_permanent_always_available_rows[iid] = label
                self._shop_permanent_buyable[iid] = False
        power_tree = self.shop_permanent_power_tree
        power_tree.delete(*power_tree.get_children())
        self._shop_permanent_power_rows = {}
        self._shop_permanent_power_buyable = {}
        owned_powers = set(self.shop_profile.permanent_power_unlocks)
        power_filter = self.shop_permanent_power_filter_var.get()
        power_entries = sorted(
            (
                entry for entry in self._shop_power_entries
                if (
                    power_filter == 'All'
                    or (
                        power_filter == 'Owned'
                        and entry.reward_id in owned_powers
                    )
                    or (
                        power_filter == 'Not Owned'
                        and entry.reward_id not in owned_powers
                    )
                )
                and (
                    not term or term in (
                        entry.reward_id + ' ' + entry.target_id
                    ).casefold()
                )
            ),
            key=lambda item: item.reward_id.casefold(),
        )
        power_cameos = self._prepare_shop_unit_cameos(
            entry.reward_id for entry in power_entries
        )
        power_types = {
            'offensive': 'Superweapon',
            'secondary': 'Secondary',
            'aid': 'Support',
        }
        for index, entry in enumerate(power_entries):
            iid = f'permanent-power-{index}'
            price = permanent_power_price(entry.target_id)
            if entry.reward_id in owned_powers:
                state, row_tag, buyable = 'Owned', 'owned', False
            elif active_run:
                state, row_tag, buyable = (
                    'Locked: run active', 'unavailable', False
                )
            elif self.shop_profile.meta_coins < price:
                state = (
                    f'Need {gem_text(price - self.shop_profile.meta_coins)} '
                    'more'
                )
                row_tag, buyable = 'unavailable', False
            else:
                state, row_tag, buyable = 'Available', 'available', True
            reward = canonical_reward_for_id(entry.reward_id)
            options = {
                'iid': iid,
                'tags': (row_tag,),
                'values': (
                    entry.reward_id,
                    power_types.get(
                        str(reward.get('power_category') or ''), 'Power'
                    ),
                    state,
                    gem_text(price),
                ),
            }
            cameo = power_cameos.get(entry.reward_id)
            if cameo is not None:
                options['image'] = cameo
            power_tree.insert('', 'end', **options)
            self._shop_permanent_power_rows[iid] = entry.reward_id
            self._shop_permanent_power_buyable[iid] = buyable
        upgrade_tree = self.shop_upgrade_tree
        previous_upgrade_selection = upgrade_tree.selection()
        selected_upgrade_id = self.__dict__.pop(
            '_shop_upgrade_focus_id', ''
        ) or (
            self._shop_upgrade_rows.get(previous_upgrade_selection[0], '')
            if previous_upgrade_selection else ''
        )
        upgrade_tree.delete(*upgrade_tree.get_children())
        self._shop_upgrade_rows = {}
        self._shop_upgrade_buyable = {}
        for index, (upgrade_id, definition) in enumerate(
            self.shop_config.permanent_upgrades.items()
        ):
            if not definition.purchasable:
                continue
            if term and term not in (
                upgrade_id + ' ' + definition.display_name + ' '
                + ' '.join(definition.effects)
            ).casefold():
                continue
            level = self.shop_profile.upgrade_level(upgrade_id)
            maxed = level >= definition.max_level
            price = (
                None if maxed
                else permanent_upgrade_price(upgrade_id, level + 1)
            )
            if maxed:
                state, row_tag, buyable = 'Maximum level', 'maxed', False
            elif active_run:
                state, row_tag, buyable = 'Locked: run active', 'unavailable', False
            elif self.shop_profile.meta_coins < price:
                state = (
                    f'Need {gem_text(price - self.shop_profile.meta_coins)} '
                    'more'
                )
                row_tag, buyable = 'unavailable', False
            else:
                state, row_tag, buyable = 'Available', 'available', True
            next_price = 'Max' if maxed else gem_text(price)
            level_text = f'{level} / {definition.max_level}'
            if upgrade_id == 'global_production_speed':
                current_percent = level * 10
                level_text = (
                    f'{current_percent}% MAX' if maxed else
                    f'{current_percent}→{(level + 1) * 10}%'
                )
            iid = f'upgrade-{index}'
            upgrade_tree.insert(
                '', 'end', iid=iid,
                tags=(row_tag,),
                values=(
                    definition.display_name,
                    '◀' if level > 0 else '',
                    level_text,
                    '▶' if not maxed else '',
                    state,
                    next_price,
                ),
            )
            self._shop_upgrade_rows[iid] = upgrade_id
            self._shop_upgrade_buyable[iid] = buyable
            if upgrade_id == selected_upgrade_id:
                upgrade_tree.selection_set(iid)
                upgrade_tree.focus(iid)
                upgrade_tree.see(iid)
        self._refresh_permanent_buffs(active_run)
        self._refresh_permanent_power_buffs(active_run)
        self.refresh_permanent_power_button()
        self.configure_shop_tree_tags()

    def _refresh_permanent_buffs(self, active_run):
        tree = self.shop_permanent_buff_tree
        previous_selection = tree.selection()
        selected_reward_id = self.__dict__.pop(
            '_shop_permanent_buff_focus_reward_id', ''
        ) or (
            self._shop_permanent_buff_rows.get(previous_selection[0], '')
            if previous_selection else ''
        )
        tree.delete(*tree.get_children())
        self._shop_permanent_buff_rows = {}
        self._shop_permanent_buff_buyable = {}
        self._shop_permanent_buff_refundable = {}
        owned = set(self.shop_profile.permanent_unit_unlocks)
        owned_entries = sorted(
            (
                entry for entry in self._shop_unit_entries
                if entry.reward_id in owned
            ),
            key=lambda entry: entry.reward_id.casefold(),
        )
        labels = [entry.reward_id for entry in owned_entries]
        self._shop_permanent_buff_target_ids = {
            entry.reward_id: entry.target_id for entry in owned_entries
        }
        for target_id in sorted(shop_always_available_unit_ids()):
            label = unit_display_label(target_id)
            labels.append(label)
            self._shop_permanent_buff_target_ids[label] = target_id
        selected_label = self.shop_permanent_buff_target_var.get()
        if selected_label not in self._shop_permanent_buff_target_ids:
            selected_label = labels[0] if labels else ''
            self.shop_permanent_buff_target_var.set(selected_label)
        target_id = self._shop_permanent_buff_target_ids.get(
            selected_label, ''
        )
        entries = sorted(
            (
                entry for entry in self._shop_buff_entries
                if entry.target_id == target_id
                and (
                    not self.shop_permanent_search_var.get().strip()
                    or self.shop_permanent_search_var.get().strip().casefold()
                    in (
                        entry.reward_id + ' '
                        + self._shop_catalogue_display_name(entry, '', 0)
                    ).casefold()
                )
            ),
            key=lambda entry: entry.reward_id.casefold(),
        )
        stacks_by_reward = {
            item.reward_id: item.stacks
            for item in self.shop_profile.permanent_buffs
        }
        cameo_images = self._prepare_shop_unit_cameos(
            entry.reward_id for entry in entries
        )
        restore_iid = ''
        for index, entry in enumerate(entries):
            stacks = stacks_by_reward.get(entry.reward_id, 0)
            maximum = entry.stack_limit or 1
            maxed = stacks >= maximum
            price = permanent_buff_price(entry.target_id)
            effect_state = 'MAX' if maxed else f'Stacks {stacks} / {maximum}'
            if maxed:
                state, row_tag, buyable = 'Maximum stacks', 'maxed', False
            elif active_run:
                state, row_tag, buyable = 'Locked: run active', 'unavailable', False
            elif self.shop_profile.meta_coins < price:
                state = (
                    f'Need {gem_text(price - self.shop_profile.meta_coins)} '
                    'more'
                )
                row_tag, buyable = 'unavailable', False
            else:
                state, row_tag, buyable = 'Available', 'available', True
            iid = f'permanent-buff-{index}'
            options = {
                'iid': iid,
                'tags': (row_tag,),
                'values': (
                    self._shop_catalogue_display_name(
                        entry, effect_state, stacks,
                        buff_counts=unit_buff_counts(
                            (
                                canonical_reward_for_id(item.reward_id)
                                for item in self.shop_profile.permanent_buffs
                                for _ in range(item.stacks)
                            ),
                            entry.target_id,
                        ),
                    ),
                    '◀' if stacks and not active_run else '',
                    f'{stacks} / {maximum}',
                    '▶' if buyable else '',
                    state,
                    'Max' if maxed else gem_text(price),
                ),
            }
            cameo = cameo_images.get(entry.reward_id)
            if cameo is not None:
                options['image'] = cameo
            tree.insert('', 'end', **options)
            self._shop_permanent_buff_rows[iid] = entry.reward_id
            self._shop_permanent_buff_buyable[iid] = buyable
            self._shop_permanent_buff_refundable[iid] = bool(
                stacks and not active_run
            )
            if entry.reward_id == selected_reward_id:
                restore_iid = iid
        if restore_iid:
            tree.selection_set(restore_iid)
            tree.see(restore_iid)
        self.refresh_permanent_buff_button()

    def _refresh_permanent_power_buffs(self, active_run):
        tree = self.shop_permanent_power_buff_tree
        previous_selection = tree.selection()
        selected_reward_id = self.__dict__.pop(
            '_shop_permanent_power_buff_focus_reward_id', ''
        ) or (
            self._shop_permanent_power_buff_rows.get(previous_selection[0], '')
            if previous_selection else ''
        )
        previous_selection = tree.selection()
        selected_reward_id = self.__dict__.pop(
            '_shop_permanent_power_buff_focus_reward_id', ''
        ) or (
            self._shop_permanent_power_buff_rows.get(previous_selection[0], '')
            if previous_selection else ''
        )
        tree.delete(*tree.get_children())
        self._shop_permanent_power_buff_rows = {}
        self._shop_permanent_power_buff_buyable = {}
        self._shop_permanent_power_buff_refundable = {}
        owned = set(self.shop_profile.permanent_power_unlocks)
        owned_entries = sorted(
            (
                entry for entry in self._shop_power_entries
                if entry.reward_id in owned
            ),
            key=lambda entry: entry.reward_id.casefold(),
        )
        labels = [entry.reward_id for entry in owned_entries]
        self._shop_permanent_power_buff_target_ids = {
            entry.reward_id: entry.target_id for entry in owned_entries
        }
        selected_label = self.shop_permanent_power_buff_target_var.get()
        if selected_label not in self._shop_permanent_power_buff_target_ids:
            selected_label = labels[0] if labels else ''
            self.shop_permanent_power_buff_target_var.set(selected_label)
        target_id = self._shop_permanent_power_buff_target_ids.get(
            selected_label, ''
        )
        term = self.shop_permanent_search_var.get().strip().casefold()
        entries = sorted(
            (
                entry for entry in self._shop_power_buff_entries
                if entry.target_id == target_id
                and (
                    not term or term in (
                        entry.reward_id + ' '
                        + self._shop_catalogue_display_name(entry, '', 0)
                    ).casefold()
                )
            ),
            key=lambda entry: entry.reward_id.casefold(),
        )
        stacks_by_reward = {
            item.reward_id: item.stacks
            for item in self.shop_profile.permanent_buffs
        }
        cameo_images = self._prepare_shop_unit_cameos(
            entry.reward_id for entry in entries
        )
        restore_iid = ''
        restore_iid = ''
        for index, entry in enumerate(entries):
            stacks = stacks_by_reward.get(entry.reward_id, 0)
            maximum = entry.stack_limit or 1
            maxed = stacks >= maximum
            price = permanent_power_buff_price(entry.target_id)
            effect_state = 'MAX' if maxed else f'Stacks {stacks} / {maximum}'
            if maxed:
                state, row_tag, buyable = 'Maximum stacks', 'maxed', False
            elif active_run:
                state, row_tag, buyable = (
                    'Locked: run active', 'unavailable', False
                )
            elif self.shop_profile.meta_coins < price:
                state = (
                    f'Need {gem_text(price - self.shop_profile.meta_coins)} '
                    'more'
                )
                row_tag, buyable = 'unavailable', False
            else:
                state, row_tag, buyable = 'Available', 'available', True
            iid = f'permanent-power-buff-{index}'
            options = {
                'iid': iid,
                'tags': (row_tag,),
                'values': (
                    self._shop_catalogue_display_name(
                        entry, effect_state, stacks
                    ),
                    '◀' if stacks and not active_run else '',
                    f'{stacks} / {maximum}',
                    '▶' if buyable else '',
                    state,
                    'Max' if maxed else gem_text(price),
                ),
            }
            cameo = cameo_images.get(entry.reward_id)
            if cameo is not None:
                options['image'] = cameo
            tree.insert('', 'end', **options)
            self._shop_permanent_power_buff_rows[iid] = entry.reward_id
            self._shop_permanent_power_buff_buyable[iid] = buyable
            self._shop_permanent_power_buff_refundable[iid] = bool(
                stacks and not active_run
            )
            if entry.reward_id == selected_reward_id:
                restore_iid = iid
        if restore_iid:
            tree.selection_set(restore_iid)
            tree.see(restore_iid)
            if entry.reward_id == selected_reward_id:
                restore_iid = iid
        if restore_iid:
            tree.selection_set(restore_iid)
            tree.see(restore_iid)
        self.refresh_permanent_power_buff_button()

    def refresh_permanent_power_button(self, _event=None):
        selected = self.shop_permanent_power_tree.selection()
        allowed = bool(
            selected
            and self._shop_permanent_power_buyable.get(selected[0], False)
        )
        self.shop_permanent_power_button.configure(
            state='normal' if allowed else 'disabled'
        )
        owned_selected = bool(
            selected
            and self._shop_permanent_power_rows.get(selected[0], '')
            in self.shop_profile.permanent_power_unlocks
        )
        self.shop_permanent_power_buffs_button.configure(
            state='normal' if owned_selected else 'disabled'
        )
        if not selected:
            self.shop_permanent_power_info_var.set(
                'Select a superweapon or support power.'
            )
            self.shop_permanent_power_button.configure(text='Select a Power')
            return
        values = self.shop_permanent_power_tree.item(selected[0], 'values')
        self.shop_permanent_power_info_var.set(
            f'{values[0]} • {values[1]} • {values[2]} • {values[3]}. '
            'Choose powers for your next run in Shop Setup; '
            'they use no unit slots.'
        )
        self.shop_permanent_power_button.configure(
            text=f'Buy {values[0]} — {values[3]}' if allowed else values[2]
        )

    def refresh_permanent_power_buff_button(self, _event=None):
        selected = self.shop_permanent_power_buff_tree.selection()
        allowed = bool(
            selected
            and self._shop_permanent_power_buff_buyable.get(selected[0], False)
        )
        self.shop_permanent_power_buff_button.configure(
            state='normal' if allowed else 'disabled'
        )
        self.shop_permanent_power_buff_max_button.configure(
            state='normal' if allowed else 'disabled'
        )
        if not selected:
            self.shop_permanent_power_buff_info_var.set(
                'Select a permanently unlocked power, then choose a buff.'
            )
            self.shop_permanent_power_buff_button.configure(
                text='Select a Permanent Power Buff'
            )
            return
        values = self.shop_permanent_power_buff_tree.item(
            selected[0], 'values'
        )
        self.shop_permanent_power_buff_info_var.set(
            f'{values[0]} • {values[2]} • {values[4]} • Next: {values[5]}.'
        )
        self.shop_permanent_power_buff_button.configure(
            text=(
                f'Buy Permanent Stack — {values[5]}'
                if allowed else values[4]
            )
        )

    def refresh_permanent_buff_button(self, _event=None):
        if not hasattr(self, 'shop_permanent_buff_button'):
            return
        selected = self.shop_permanent_buff_tree.selection()
        allowed = bool(
            selected
            and self._shop_permanent_buff_buyable.get(selected[0], False)
        )
        self.shop_permanent_buff_button.configure(
            state='normal' if allowed else 'disabled'
        )
        self.shop_permanent_buff_max_button.configure(
            state='normal' if allowed else 'disabled'
        )
        if not selected:
            self.shop_permanent_buff_info_var.set(
                'Select a permanently unlocked unit, then choose a buff.'
            )
            self.shop_permanent_buff_button.configure(
                text='Select a Permanent Buff'
            )
            return
        values = self.shop_permanent_buff_tree.item(selected[0], 'values')
        self.shop_permanent_buff_info_var.set(
            f'{values[0]} • {values[2]} • {values[4]} • Next: {values[5]}.'
        )
        self.shop_permanent_buff_button.configure(
            text=(
                f'Buy Permanent Stack — {values[5]}'
                if allowed else values[4]
            )
        )
        self.refresh_permanent_purchase_buttons()

    def buy_selected_permanent_unit(self):
        selected = self.shop_permanent_unit_tree.selection()
        if not selected:
            return
        if selected[0] in self._shop_permanent_always_available_rows:
            self.open_selected_permanent_unit_buffs()
            return
        reward_id = self._shop_permanent_rows.get(selected[0])
        if not reward_id:
            return
        if reward_id in self.shop_profile.permanent_unit_unlocks:
            self.open_selected_permanent_unit_buffs()
            return
        try:
            outcome = self.shop_service.purchase_permanent_unit(reward_id)
        except ShopTransitionError as exc:
            self._set_shop_message(exc, error=True)
        else:
            if outcome.validation.allowed:
                self.shop_permanent_buff_target_var.set(reward_id)
            self._report_profile_purchase(outcome, reward_id)
        self.refresh_shop_mode()

    def buy_selected_permanent_power(self):
        selected = self.shop_permanent_power_tree.selection()
        if not selected:
            return
        reward_id = self._shop_permanent_power_rows.get(selected[0])
        if not reward_id:
            return
        try:
            outcome = self.shop_service.purchase_permanent_power(reward_id)
        except ShopTransitionError as exc:
            self._set_shop_message(exc, error=True)
        else:
            if outcome.validation.allowed:
                self.shop_permanent_power_buff_target_var.set(reward_id)
            self._report_profile_purchase(outcome, reward_id)
        self.refresh_shop_mode()

    def on_shop_upgrade_tree_click(self, event):
        tree = self.shop_upgrade_tree
        row_id = tree.identify_row(event.y)
        column = tree.identify_column(event.x)
        if not row_id or column not in {'#2', '#4'}:
            return None
        upgrade_id = self._shop_upgrade_rows.get(row_id, '')
        definition = self.shop_config.permanent_upgrades.get(upgrade_id)
        if definition is None:
            return 'break'
        level = self.shop_profile.upgrade_level(upgrade_id)
        tree.selection_set(row_id)
        tree.focus(row_id)
        if column == '#2' and level > 0:
            self.remove_selected_permanent_upgrade()
        elif column == '#4' and level < definition.max_level:
            self.buy_selected_permanent_upgrade()
        return 'break'

    def on_shop_upgrade_tree_double_click(self, event):
        tree = self.shop_upgrade_tree
        row_id = tree.identify_row(event.y)
        if not row_id:
            return 'break'
        if tree.identify_column(event.x) in {'#2', '#4'}:
            return self.on_shop_upgrade_tree_click(event)
        tree.selection_set(row_id)
        tree.focus(row_id)
        self.buy_selected_permanent_upgrade()
        return 'break'

    def buy_selected_permanent_upgrade(self, _event=None):
        selected = self.shop_upgrade_tree.selection()
        if not selected:
            return
        upgrade_id = self._shop_upgrade_rows.get(selected[0])
        if not upgrade_id:
            return
        self._shop_upgrade_focus_id = upgrade_id
        try:
            outcome = self.shop_service.purchase_permanent_upgrade(upgrade_id)
        except ShopTransitionError as exc:
            self._set_shop_message(exc, error=True)
        else:
            self._report_profile_purchase(outcome, upgrade_id)
        self.refresh_shop_mode()

    def remove_selected_permanent_upgrade(self):
        selected = self.shop_upgrade_tree.selection()
        if not selected:
            return
        upgrade_id = self._shop_upgrade_rows.get(selected[0])
        if not upgrade_id:
            return
        self._shop_upgrade_focus_id = upgrade_id
        try:
            outcome = self.shop_service.refund_permanent_upgrade(upgrade_id)
        except ShopTransitionError as exc:
            self._set_shop_message(exc, error=True)
        else:
            if outcome.validation.allowed:
                self._set_shop_message(
                    f'Removed one {upgrade_id} level. Refunded '
                    f'{gem_text(outcome.validation.cost)}.'
                )
            else:
                self._set_shop_message(
                    'Upgrade adjustment failed: '
                    f'{outcome.validation.result.value.replace("_", " ")}.',
                    error=True,
                )
        self.refresh_shop_mode()

    def on_shop_permanent_buff_tree_click(self, event):
        tree = self.shop_permanent_buff_tree
        row_id = tree.identify_row(event.y)
        column = tree.identify_column(event.x)
        if not row_id or column not in {'#2', '#4'}:
            return None
        tree.selection_set(row_id)
        tree.focus(row_id)
        if column == '#2' and self._shop_permanent_buff_refundable.get(
            row_id, False
        ):
            self.refund_selected_permanent_buff()
        elif column == '#4' and self._shop_permanent_buff_buyable.get(
            row_id, False
        ):
            self.buy_selected_permanent_buff()
        return 'break'

    def refund_selected_permanent_buff(self):
        selected = self.shop_permanent_buff_tree.selection()
        if not selected:
            return
        reward_id = self._shop_permanent_buff_rows.get(selected[0])
        if not reward_id:
            return
        self._shop_permanent_buff_focus_reward_id = reward_id
        try:
            outcome = self.shop_service.refund_permanent_unit_buff(reward_id)
        except ShopTransitionError as exc:
            self._set_shop_message(exc, error=True)
        else:
            if outcome.validation.allowed:
                self._set_shop_message(
                    f'Removed one {reward_id} stack. Refunded '
                    f'{gem_text(outcome.validation.cost)}.'
                )
            else:
                self._set_shop_message(
                    'Buff adjustment failed: '
                    f'{outcome.validation.result.value.replace("_", " ")}.',
                    error=True,
                )
        self.refresh_shop_mode()

    def buy_selected_permanent_buff(self, *, buy_max=False):
        selected = self.shop_permanent_buff_tree.selection()
        if not selected:
            return
        reward_id = self._shop_permanent_buff_rows.get(selected[0])
        if not reward_id:
            return
        self._shop_permanent_buff_focus_reward_id = reward_id
        try:
            outcome = self.shop_service.purchase_permanent_buff(
                reward_id, buy_max=buy_max
            )
        except ShopTransitionError as exc:
            self._set_shop_message(exc, error=True)
        else:
            self._report_profile_purchase(outcome, reward_id)
        self.refresh_shop_mode()

    def on_shop_permanent_power_buff_tree_click(self, event):
        tree = self.shop_permanent_power_buff_tree
        row_id = tree.identify_row(event.y)
        column = tree.identify_column(event.x)
        if not row_id or column not in {'#2', '#4'}:
            return None
        tree.selection_set(row_id)
        tree.focus(row_id)
        if column == '#2' and self._shop_permanent_power_buff_refundable.get(
            row_id, False
        ):
            self.refund_selected_permanent_power_buff()
        elif column == '#4' and self._shop_permanent_power_buff_buyable.get(
            row_id, False
        ):
            self.buy_selected_permanent_power_buff()
        return 'break'

    def refund_selected_permanent_power_buff(self):
        selected = self.shop_permanent_power_buff_tree.selection()
        if not selected:
            return
        reward_id = self._shop_permanent_power_buff_rows.get(selected[0])
        if not reward_id:
            return
        self._shop_permanent_power_buff_focus_reward_id = reward_id
        try:
            outcome = self.shop_service.refund_permanent_power_buff(reward_id)
        except ShopTransitionError as exc:
            self._set_shop_message(exc, error=True)
        else:
            if outcome.validation.allowed:
                self._set_shop_message(
                    f'Removed one {reward_id} stack. Refunded '
                    f'{gem_text(outcome.validation.cost)}.'
                )
            else:
                self._set_shop_message(
                    'Buff adjustment failed: '
                    f'{outcome.validation.result.value.replace("_", " ")}.',
                    error=True,
                )
        self.refresh_shop_mode()

    def buy_selected_permanent_power_buff(self, *, buy_max=False):
        selected = self.shop_permanent_power_buff_tree.selection()
        if not selected:
            return
        reward_id = self._shop_permanent_power_buff_rows.get(selected[0])
        if not reward_id:
            return
        self._shop_permanent_power_buff_focus_reward_id = reward_id
        try:
            outcome = self.shop_service.purchase_permanent_buff(
                reward_id, buy_max=buy_max
            )
        except ShopTransitionError as exc:
            self._set_shop_message(exc, error=True)
        else:
            self._report_profile_purchase(outcome, reward_id)
        self.refresh_shop_mode()

    def _report_profile_purchase(self, outcome, item_id):
        validation = outcome.validation
        if validation.allowed and outcome.quantity > 1:
            self._set_shop_message(
                f'Purchased {outcome.quantity} stacks of {item_id} '
                f'for {gem_text(validation.cost)}.'
            )
        elif validation.allowed:
            self._set_shop_message(
                f'Purchased {item_id} for {gem_text(validation.cost)}.'
            )
        else:
            self._set_shop_message(
                f'Purchase failed: {validation.result.value.replace("_", " ")}.',
                error=True,
            )
