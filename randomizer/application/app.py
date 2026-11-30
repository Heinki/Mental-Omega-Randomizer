"""Compose launcher controllers into the Tk application."""

import uuid

from randomizer.coop import feature

from ._dependencies import (
    ARSENAL_FACTIONS,
    ARSENAL_POWER_TYPES,
    ARSENAL_TIERS,
    ARSENAL_UNIT_TYPES,
    APP_VERSION,
    BUFF_TYPES,
    CAMPAIGN_FILTERS,
    DEFAULT_MISSION_GOAL,
    DEFAULT_PROGRESSION_MODE,
    DEFAULT_REWARDS_PER_CHECK,
    DIFFICULTIES,
    EVA_VOICE_CHOICES,
    ENEMY_BUFF_DEFINITIONS,
    ENEMY_BUFF_GROUP_DEFINITIONS,
    GAME_SPEEDS,
    MAIN_REWARD_WEIGHT_TYPES,
    MAX_REWARDS_PER_CHECK,
    PLAYER_COLORS,
    POWER_BUFF_TYPES,
    POWER_BUFF_WEIGHT_TYPES,
    PROGRESSION_MODES,
    REWARD_MODES,
    STARTING_REWARD_TYPE_DEFINITIONS,
    UNIT_BUFF_WEIGHT_TYPES,
    WINDOW_ICON_PATH,
    clamp_int,
    load_config,
    log_event,
    normalize_reward_weights,
    normalize_arsenal_settings,
    normalize_enemy_scaling_settings,
    queue,
    tk,
    valid_choice,
)

from .window import WindowController
from .update_controller import UpdateController
from .state_controller import StateController
from .reward_controller import RewardController
from .shop_controller import ShopController
from .advanced_settings import AdvancedSettingsController
from .starting_unlocks import StartingUnlocksController
from .power_buff_settings import PowerBuffSettingsController
from .progression_controller import ProgressionController
from .seed_controller import SeedController
from .launch_controller import LaunchController
from .unlock_data import UnlockDataController
from .unlock_view import UnlockViewController
from .enemy_scaling import EnemyScalingController
from .archipelago_controller import ArchipelagoController
from .coop_controller import CoopController
from .challenge_controller import ChallengeController
from .final_fortress_controller import FinalFortressController
from .conquest_controller import ConquestController


from .progression_battles import ProgressionBattlesController


class LauncherApp(
    ConquestController,
    ProgressionBattlesController,
    UpdateController,
    FinalFortressController,
    ChallengeController,
    WindowController,
    ShopController,
    StateController,
    RewardController,
    AdvancedSettingsController,
    StartingUnlocksController,
    PowerBuffSettingsController,
    ProgressionController,
    CoopController,
    SeedController,
    LaunchController,
    UnlockDataController,
    UnlockViewController,
    EnemyScalingController,
    ArchipelagoController,
    tk.Tk,
):
    def __init__(self):
        super().__init__()
        self.title(f'Mental Omega Randomizer Launcher v{APP_VERSION}')
        if WINDOW_ICON_PATH.is_file():
            try:
                self.iconbitmap(str(WINDOW_ICON_PATH))
            except (OSError, tk.TclError):
                pass
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        minimum_width = min(480, max(1, screen_width - 80))
        minimum_height = min(360, max(1, screen_height - 100))
        window_width = min(
            1600, max(minimum_width, screen_width - 160)
        )
        window_height = min(
            1000, max(minimum_height, screen_height - 120)
        )
        window_x = max(0, (screen_width - window_width) // 2)
        window_y = max(0, (screen_height - window_height) // 2)
        self.geometry(
            f'{window_width}x{window_height}+{window_x}+{window_y}'
        )
        self.minsize(minimum_width, minimum_height)
        self.resizable(True, True)
        self.protocol('WM_DELETE_WINDOW', self.close_launcher)

        self.missions = []
        self._mission_by_code = {}
        self.config = load_config()
        if not feature.COOP_FEATURE_ENABLED:
            self.config['coop_mode'] = False
        archipelago_config = self.config.setdefault('archipelago', {})
        self.archipelago_client_uuid = str(
            archipelago_config.get('client_uuid') or uuid.uuid4()
        )
        saved_archipelago_server = str(
            archipelago_config.get('server') or 'archipelago.gg'
        ).strip()
        if saved_archipelago_server.casefold() in {
            'archipelaog.gg',
            'ws://archipelaog.gg',
            'wss://archipelaog.gg',
            'ws://archipelago.gg',
            'wss://archipelago.gg',
        }:
            saved_archipelago_server = 'archipelago.gg'
        self.archipelago_server_var = tk.StringVar(
            value=saved_archipelago_server
        )
        self.archipelago_port_var = tk.StringVar(
            value=str(archipelago_config.get('port', 38281))
        )
        self.archipelago_slot_var = tk.StringVar(
            value=str(
                archipelago_config.get(
                    'slot_name', self.config.get('player_name', 'Commander')
                )
            )
        )
        self.archipelago_password_var = tk.StringVar(value='')
        self.archipelago_chat_var = tk.StringVar(value='')
        self.archipelago_status_var = tk.StringVar(value='Disconnected')
        self.archipelago_yaml_status_var = tk.StringVar(
            value='Save Player YAML with your Settings and Advanced choices for a new room.'
        )
        self._archipelago_yaml_text = ''
        self._archipelago_gameplay_locked = False
        self._archipelago_locked_widget_states = {}
        self._archipelago_gameplay_widgets = ()
        self._archipelago_connection_widgets = ()
        self._archipelago_session = None
        self._archipelago_slot_data = {}
        self._archipelago_item_names = {}
        self._archipelago_players = {}
        self._archipelago_location_info = {}
        self._archipelago_local_victories = {}
        self._archipelago_logic_spheres = {}
        self._archipelago_potential_reward_count_cache = None
        self._archipelago_server_checked_locations = set()
        self._archipelago_displayed_receipts = set()
        self._archipelago_last_status = None
        self._archipelago_connection_error = ''
        self._archipelago_session_validated = False
        self._archipelago_standalone_state = None
        self._archipelago_standalone_config = None
        self._archipelago_cached_state = None
        # State migration can query the active progression mode before the
        # Shop controller's full initialization later in this constructor.
        self._shop_launch_run = None
        self._shop_launch_mission_pool = ()
        self.dark_mode_var = tk.BooleanVar(value=bool(self.config.get('dark_mode', False)))
        self.hide_reward_details_var = tk.BooleanVar(
            value=bool(self.config.get('hide_reward_details', False))
        )
        self.hide_locked_grid_missions_var = tk.BooleanVar(
            value=bool(self.config.get('hide_locked_grid_missions', False))
        )
        self.state = self.load_state()
        self.migrate_state()
        self._reward_settings_override = None
        self._starting_defense_ids_override = None
        self._starting_unit_ids_override = None
        self._arsenal_override = None
        self.active_game_process = None
        self.active_hook = None
        self.active_mission_attempt = None
        self.mission_sort_column = None
        self.mission_sort_reverse = False
        self.grid_render_signature = None
        self.grid_tile_widgets = {}
        self.grid_tile_signatures = {}
        self.grid_configured_width = 0
        self.grid_configured_height = 0
        self.settings_panel_visible = True
        self.selected_index = tk.IntVar(value=0)
        difficulty_default = valid_choice(
            self.config.get('difficulty'),
            [name for name, _ in DIFFICULTIES],
            self.read_spawn_difficulty(),
        )
        game_speed_default = valid_choice(
            self.config.get('game_speed'),
            [name for name, _ in GAME_SPEEDS],
            self.read_spawn_game_speed(),
        )
        campaign_default = valid_choice(
            self.state.get('campaign_filter', self.config.get('campaign_filter')),
            CAMPAIGN_FILTERS,
            CAMPAIGN_FILTERS[0],
        )
        self.difficulty_var = tk.StringVar(value=difficulty_default)
        self.game_speed_var = tk.StringVar(value=game_speed_default)
        self.campaign_var = tk.StringVar(value=campaign_default)
        self.player_color_var = tk.StringVar(value=valid_choice(
            self.config.get('player_color'), PLAYER_COLORS, PLAYER_COLORS[0]
        ))
        self.rainbowizer_var = tk.BooleanVar(
            value=bool(self.config.get('rainbowizer', False))
        )
        self.eva_voice_var = tk.StringVar(value=valid_choice(
            self.config.get('eva_voice'),
            EVA_VOICE_CHOICES,
            EVA_VOICE_CHOICES[0],
        ))
        # The seed field is an input for an explicitly requested seed, not a
        # display of the active run.  Prefilling it with the active seed makes
        # the next "Generate Seed" action silently replay the old run.
        self.seed_var = tk.StringVar(value=(
            self.config.get('seed', '') if not self.state else ''
        ))
        default_goal = self.state.get('mission_goal', self.config.get('mission_goal', DEFAULT_MISSION_GOAL))
        self.mission_goal_var = tk.IntVar(value=int(default_goal or DEFAULT_MISSION_GOAL))
        default_rewards_per_check = clamp_int(
            self.state.get('rewards_per_check', self.config.get('rewards_per_objective', DEFAULT_REWARDS_PER_CHECK)),
            1,
            MAX_REWARDS_PER_CHECK,
            DEFAULT_REWARDS_PER_CHECK,
        )
        self.rewards_per_check_var = tk.IntVar(value=default_rewards_per_check)
        self.rewards_on_victory_only_var = tk.BooleanVar(
            value=bool(self.state.get(
                'rewards_on_victory_only',
                self.config.get('rewards_on_victory_only', False),
            ))
        )
        self.use_act_reward_multipliers_var = tk.BooleanVar(
            value=bool(self.state.get(
                'use_act_based_reward_multipliers',
                self.config.get('use_act_based_reward_multipliers', True),
            ))
        )
        generation_config = self.config.get('generation', {})
        arsenal_settings = normalize_arsenal_settings(
            generation_config.get('arsenal')
        )
        enabled_arsenal_factions = set(arsenal_settings['factions'])
        self.arsenal_faction_vars = {
            faction: tk.BooleanVar(value=faction in enabled_arsenal_factions)
            for faction in ARSENAL_FACTIONS
        }
        self.arsenal_roster_size_vars = {
            tier: {
                unit_type: tk.IntVar(
                    value=arsenal_settings['roster_sizes'][tier][unit_type]
                )
                for unit_type in ARSENAL_UNIT_TYPES
            }
            for tier in ARSENAL_TIERS
        }
        self.arsenal_power_count_vars = {
            power_type: tk.IntVar(
                value=arsenal_settings['power_counts'][power_type]
            )
            for power_type in ARSENAL_POWER_TYPES
        }
        self.excluded_mission_codes = {
            str(code).upper()
            for code in generation_config.get('excluded_mission_codes', [])
            if str(code).strip()
        }
        self.excluded_coop_mission_codes = {
            str(code).upper()
            for code in generation_config.get('excluded_coop_mission_codes', [])
            if str(code).strip()
        }
        self.excluded_challenge_mission_codes = {
            str(code).upper()
            for code in generation_config.get('excluded_challenge_mission_codes', [])
            if str(code).strip()
        }
        self.excluded_unit_access_ids = {
            str(unit_id).upper()
            for unit_id in generation_config.get('excluded_unit_access_ids', [])
            if str(unit_id).strip()
        }
        self.excluded_superweapon_ids = {
            str(power_id).upper()
            for power_id in generation_config.get('excluded_superweapon_ids', [])
            if str(power_id).strip()
        }
        raw_buff_exclusions = generation_config.get('excluded_unit_buff_types', {})
        self.excluded_unit_buff_types = {
            str(unit_id).upper(): {
                str(buff_type)
                for buff_type in buff_types
                if str(buff_type).strip()
            }
            for unit_id, buff_types in (
                raw_buff_exclusions.items()
                if isinstance(raw_buff_exclusions, dict) else ()
            )
            if str(unit_id).strip() and isinstance(buff_types, list)
        }
        self.advanced_buff_unit_id = ''
        raw_power_buff_exclusions = generation_config.get(
            'excluded_power_buff_types', {}
        )
        self.excluded_power_buff_types = {
            str(power_id).upper(): {
                str(buff_type)
                for buff_type in buff_types
                if str(buff_type).strip()
            }
            for power_id, buff_types in (
                raw_power_buff_exclusions.items()
                if isinstance(raw_power_buff_exclusions, dict) else ()
            )
            if str(power_id).strip() and isinstance(buff_types, list)
        }
        self.advanced_power_buff_id = ''
        reward_mode_default = valid_choice(
            self.state.get('reward_mode', generation_config.get('reward_mode')),
            REWARD_MODES,
            REWARD_MODES[0],
        )
        self.reward_mode_var = tk.StringVar(value=reward_mode_default)
        configured_progression_mode = self.config.get('progression_mode')
        saved_progression_mode = (
            configured_progression_mode
            if configured_progression_mode == 'Shop Mode'
            else self.state.get('progression_mode', configured_progression_mode)
        )
        progression_mode_default = valid_choice(
            saved_progression_mode,
            PROGRESSION_MODES,
            DEFAULT_PROGRESSION_MODE,
        )
        self.progression_mode_var = tk.StringVar(value=progression_mode_default)
        category = self.config.get('mission_category')
        if category not in {'campaign', 'coop', 'challenge'}:
            category = 'coop' if self.config.get('coop_mode') else 'campaign'
        self.mission_category_var = tk.StringVar(value=category)
        self.challenge_player_count_var = tk.StringVar(value=str(
            self.config.get('challenge_player_count', 1)
        ))
        self.challenge_country_var = tk.StringVar(value=str(
            self.config.get('challenge_country') or 'UnitedStates'
        ))
        self.challenge_ai_enabled_var = tk.BooleanVar(
            value=bool(self.config.get('challenge_ai_enabled', False))
        )
        self.challenge_ai_country_var = tk.StringVar(value=str(
            self.config.get('challenge_ai_country') or 'USSR'
        ))
        self.challenge_ai_color_var = tk.StringVar(value=str(
            self.config.get('challenge_ai_color') or 'Red'
        ))
        self.challenge_ai_difficulty_var = tk.StringVar(value=valid_choice(
            self.config.get('challenge_ai_difficulty'), ('Easy', 'Normal', 'Hard'), 'Normal',
        ))
        self.challenge_solo_color_var = tk.StringVar(value=str(
            self.config.get('challenge_solo_color') or 'Teal'
        ))
        self.coop_player_count_var = self.challenge_player_count_var
        self.coop_mode_var = tk.BooleanVar(value=(
            category == 'coop' or (category == 'challenge'
                                  and self.challenge_player_count_var.get() == '2')
        ))
        if category == 'challenge' and self.progression_mode_var.get() == 'Shop Mode':
            self.progression_mode_var.set('Grid Mode')
        grid_state = self.state.get('grid', {}) if isinstance(self.state.get('grid'), dict) else {}
        self.required_victory_missions_var = tk.StringVar(value=str(self.config.get('required_victory_missions', 1)))
        self.mission_unlock_mode_var = tk.StringVar(value=self.config.get('mission_unlock_mode', 'Standard'))
        self.grid_two_starts_var = tk.BooleanVar(
            value=bool(grid_state.get(
                'two_start_positions',
                self.config.get('grid_two_start_positions', False),
            ))
        )
        self.unlock_all_grid_rewards_var = tk.BooleanVar(
            value=bool(self.state.get(
                'unlock_all_rewards_after_final_grid_mission',
                self.config.get('unlock_all_rewards_after_final_grid_mission', False),
            ))
        )
        self.restrict_final_mission_rewards_var = tk.BooleanVar(
            value=bool(self.state.get(
                'restrict_final_mission_rewards',
                self.config.get('restrict_final_mission_rewards', True),
            ))
        )
        self.include_challenge_missions_var = tk.BooleanVar(
            value=bool(generation_config.get('include_challenge_missions', False))
        )
        self.include_no_build_missions_var = tk.BooleanVar(
            value=bool(generation_config.get('include_no_build_missions', True))
        )
        self.include_no_build_production_missions_var = tk.BooleanVar(
            value=bool(generation_config.get('include_no_build_production_missions', True))
        )
        self.include_operation_missions_var = tk.BooleanVar(
            value=bool(generation_config.get('include_operation_missions', True))
        )
        self.prioritize_no_build_missions_var = tk.BooleanVar(
            value=bool(generation_config.get('prioritize_no_build_missions', False))
        )
        reward_settings = self.config_reward_settings()
        enemy_settings = normalize_enemy_scaling_settings(
            reward_settings.get('enemy_scaling')
        )
        self.manual_starting_reward_names = set(
            reward_settings['starting_unlock_rewards']
        )
        enabled_buff_types = set(reward_settings['enabled_buff_types'])
        self.buff_allied_helpers_var = tk.BooleanVar(
            value=bool(generation_config.get('buff_allied_helpers', False))
        )
        self.failure_assistance_var = tk.BooleanVar(
            value=bool(generation_config.get('failure_assistance', False))
        )
        self.enemy_maximum_total_buffs_var = tk.IntVar(
            value=enemy_settings['maximum_total_buffs']
        )
        allowed_enemy_buffs = set(enemy_settings['allowed_buff_ids'])
        self.enemy_buff_enabled_vars = {
            definition['id']: tk.BooleanVar(
                value=definition['id'] in allowed_enemy_buffs
            )
            for definition in ENEMY_BUFF_DEFINITIONS
        }
        self.enemy_buff_cap_vars = {
            definition['id']: tk.IntVar(
                value=enemy_settings['caps'][definition['id']]
            )
            for definition in ENEMY_BUFF_DEFINITIONS
        }
        self.enemy_buff_group_vars = {
            group['id']: tk.BooleanVar(value=any(
                effect_id in allowed_enemy_buffs
                for effect_id in group['effect_ids']
            ))
            for group in ENEMY_BUFF_GROUP_DEFINITIONS
        }
        self.randomize_unit_access_var = tk.BooleanVar(
            value=reward_settings['randomize_unit_access']
        )
        self.limit_access_rewards_var = tk.BooleanVar(
            value=reward_settings['access_limits']['enabled']
        )
        self.unit_access_limit_var = tk.IntVar(
            value=reward_settings['access_limits']['units']
        )
        self.power_access_limit_var = tk.IntVar(
            value=reward_settings['access_limits']['powers']
        )
        self.start_with_tier_one_units_var = tk.BooleanVar(
            value=reward_settings['start_with_tier_one_units']
        )
        self.start_with_tier_one_defenses_var = tk.BooleanVar(
            value=reward_settings['start_with_tier_one_defenses']
        )
        self.starting_reward_count_var = tk.StringVar(
            value=str(reward_settings['starting_reward_count'])
        )
        allowed_starting_reward_types = set(
            reward_settings['starting_reward_types']
        )
        self.starting_reward_type_vars = {
            definition['id']: tk.BooleanVar(
                value=definition['id'] in allowed_starting_reward_types
            )
            for definition in STARTING_REWARD_TYPE_DEFINITIONS
        }
        self.include_defensive_buildings_var = tk.BooleanVar(
            value=reward_settings['include_defensive_buildings']
        )
        self.include_special_buildings_var = tk.BooleanVar(
            value=reward_settings['include_special_buildings']
        )
        self.include_special_rewards_var = tk.BooleanVar(
            value=reward_settings['include_special_rewards']
        )
        self.unlimited_hero_units_var = tk.BooleanVar(
            value=reward_settings['unlimited_hero_units']
        )
        self.unlimited_buildings_var = tk.BooleanVar(
            value=reward_settings['unlimited_buildings']
        )
        self.share_chaos_role_buffs_var = tk.BooleanVar(
            value=reward_settings['share_chaos_role_buffs']
        )
        self.include_buff_rewards_var = tk.BooleanVar(
            value=reward_settings['include_buff_rewards']
        )
        self.include_superweapon_rewards_var = tk.BooleanVar(
            value=reward_settings['include_superweapon_rewards']
        )
        self.include_secondary_superweapon_rewards_var = tk.BooleanVar(
            value=reward_settings['include_secondary_superweapon_rewards']
        )
        self.include_aid_power_rewards_var = tk.BooleanVar(
            value=reward_settings['include_aid_power_rewards']
        )
        self.include_power_buff_rewards_var = tk.BooleanVar(
            value=reward_settings['include_power_buff_rewards']
        )
        self.buff_type_vars = {
            buff_type['id']: tk.BooleanVar(value=buff_type['id'] in enabled_buff_types)
            for buff_type in BUFF_TYPES
        }
        enabled_power_buff_types = set(
            reward_settings['enabled_power_buff_types']
        )
        self.power_buff_type_vars = {
            buff_type['id']: tk.BooleanVar(
                value=buff_type['id'] in enabled_power_buff_types
            )
            for buff_type in POWER_BUFF_TYPES
        }
        reward_weights = normalize_reward_weights(
            reward_settings.get('reward_weights')
        )
        self.main_reward_weight_vars = {
            definition['id']: tk.IntVar(
                value=reward_weights['main'][definition['id']]
            )
            for definition in MAIN_REWARD_WEIGHT_TYPES
        }
        self.unit_buff_weight_vars = {
            weight_id: tk.IntVar(
                value=reward_weights['unit_buffs'][weight_id]
            )
            for weight_id, _label in UNIT_BUFF_WEIGHT_TYPES
        }
        self.power_buff_weight_vars = {
            weight_id: tk.IntVar(
                value=reward_weights['power_buffs'][weight_id]
            )
            for weight_id, _label in POWER_BUFF_WEIGHT_TYPES
        }
        if self.unlimited_hero_units_var.get():
            self.buff_type_vars['build_limit'].set(False)
        if self.unlimited_buildings_var.get():
            self.buff_type_vars['building_limit'].set(False)
        self.log_visible_var = tk.BooleanVar(value=False)
        self.mission_search_var = tk.StringVar(value='')
        self.unlock_dashboard_search_var = tk.StringVar(value='')
        self.unlock_search_var = tk.StringVar(value='')
        self.header_summary_var = tk.StringVar(value='')
        self.unlock_search_current = None
        self.cameo_photo_cache = {}
        self.unlock_cameo_images = {}
        self.advanced_pool_images = {}
        self.cameo_retry_count = 0
        self.cameo_retry_after_id = None
        self._unlocks_view_dirty = True
        self._enemy_buffs_view_dirty = True
        self.busy_depth = 0
        self.ui_queue = queue.Queue()
        from randomizer.ui.cameos import bind_cameo_loader
        bind_cameo_loader(self)
        self.initialize_challenge_defaults()
        self.initialize_shop_controller()
        self.initialize_final_fortress_controller()
        self.initialize_conquest()
        self.cleanup_generated_root_maps()
        self.disable_generated_rules_for_client()

        self.create_widgets()
        self.after(40, self.process_ui_queue)

        self.after_idle(self.start_initial_load)

    def start_initial_load(self):
        category = self.selected_mission_category()
        country = self.challenge_country_var.get()
        player_count = self.selected_challenge_player_count()
        self.run_in_background(
            'Loading randomizer…',
            'Reading missions and restoring the current run. Please wait.',
            lambda: (self.load_missions(
                category=category, country=country, player_count=player_count,
            ), self.load_initial_fortress_state()),
            self.finish_initial_load,
            self.handle_initial_load_error,
        )

    def finish_initial_load(self, result):
        missions, fortress = result
        self.apply_initial_fortress_state(fortress)
        self.apply_missions(missions)
        self.refresh_progress_view()
        self.refresh_shop_mode()
        self.initial_load_complete = True
        self.start_update_check()
        log_event(
            'launcher_ready',
            missions=len(self.missions),
            has_seed=bool(self.state),
            seed=self.state.get('seed', ''),
        )

    def handle_initial_load_error(self, exc, detail):
        self.initial_load_complete = True
        self._mission_load_error = str(exc)
        self.append_log(f'Launcher startup failed: {exc}', error=True)
        log_event('launcher_startup_failed', error=str(exc), traceback=detail)
        if not self.log_visible_var.get():
            self.toggle_log()


def main():
    app = LauncherApp()
    app.mainloop()
