"""Optional progression skirmishes and normal story order for Shop runs."""

from copy import deepcopy
import tkinter as tk
from tkinter import messagebox, ttk

from randomizer.config.player import save_config
from randomizer.core.paths import GAME_ROOT
from randomizer.shop.transitions import ShopTransitionError
from randomizer.ui.config import CAMPAIGN_FILTERS


class ProgressionBattlesController:
    def _skirmish_reference_codes(self, run=None, *, include_preview=True):
        state = self.state or {}
        codes = set(state.get('mission_order', ()))
        saved_run = run if run is not None else getattr(self, 'shop_run', None)
        codes.update(getattr(saved_run, 'eligible_mission_codes', ()))
        if include_preview and not state:
            codes.update(getattr(self, '_skirmish_preview_codes', ()))
        return {code for code in codes if str(code).startswith('SK_')}

    def _sync_skirmish_references(self, run=None):
        """Keep saved map IDs available without loading unused faction variants."""
        from randomizer.skirmish_progression import referenced_missions
        catalogue = getattr(self, '_skirmish_catalogue', ())
        codes = self._skirmish_reference_codes(run)
        signature = (id(catalogue), tuple(sorted(codes)))
        if signature == getattr(self, '_skirmish_reference_signature', None):
            return
        self._skirmish_reference_signature = signature
        native = [mission for mission in self.missions if not mission.get('skirmish')]
        self.missions = native + referenced_missions(catalogue, codes)
        self._mission_by_code = {mission['code']: mission for mission in self.missions}
        self._mission_by_code.update(getattr(self, '_skirmish_pool_lookup', {}))

    def mission_lookup(self):
        self._sync_skirmish_references()
        return super().mission_lookup()

    def advanced_skirmish_missions(self, missions):
        """Advanced exposes map exclusions once, only when maps are opted in."""
        catalogue = getattr(self, '_skirmish_catalogue', ())
        mode = 'Shop Mode' if self.shop_mode_selected() else self.progression_mode_var.get()
        campaign = self.shop_campaign_filter() if self.shop_mode_selected() else self.campaign_var.get()
        selected = self._with_skirmish_pool(missions, mode, campaign, apply_exclusions=False)
        canonical = {mission['scenario']: mission['code'] for mission in catalogue}
        return [dict(mission, code=canonical[mission['scenario']]) if mission.get('skirmish') else mission
                for mission in selected]

    def advanced_pool_bulk_entries(self, pool_key):
        entries, excluded = super().advanced_pool_bulk_entries(pool_key)
        if pool_key != 'missions':
            return entries, excluded
        entries = [entry for entry in entries if not entry['id'].startswith('SK_')]
        entries.extend(self.advanced_mission_entry(mission)
                       for mission in self.advanced_skirmish_missions(
                           [entry['mission'] for entry in entries]
                       ) if mission.get('skirmish'))
        return entries, excluded

    def advanced_pool_entry_is_visible(self, entry, pool_key):
        if entry.get('skirmish'):
            return True  # Already scoped by advanced_skirmish_missions.
        return super().advanced_pool_entry_is_visible(entry, pool_key)

    def _shop_mission(self, code):
        self._sync_skirmish_references()
        from randomizer.skirmish_factions import selected_mission
        return selected_mission(super()._shop_mission(code),
                                self.config.get('skirmish_factions', {}))

    def selected_mission(self):
        self._sync_skirmish_references()
        from randomizer.skirmish_factions import selected_mission
        mission = super().selected_mission()
        return selected_mission(mission, self.config.get('skirmish_factions', {}),
                                reward_mode=self.active_reward_mode()) or mission

    def on_reward_mode_changed(self, event=None):
        super().on_reward_mode_changed(event)
        self.refresh_progress_view(refresh_unlocks=False)

    def refresh_progress_view(self, *, refresh_unlocks=True):
        result = super().refresh_progress_view(refresh_unlocks=refresh_unlocks)
        picker = getattr(self, 'skirmish_faction_picker', None)
        if picker is not None:
            process = getattr(self, 'active_game_process', None)
            picker.set_mission(None if self.shop_mode_selected() else self.selected_mission(), editable=not (
                getattr(self, '_skirmish_busy', False)
                or (process is not None and process.poll() is None)))
        return result

    def _refresh_shop_missions(self):
        from randomizer.shop.modifiers import hidden_offer_codes
        result = super()._refresh_shop_missions()
        run = self.shop_run
        hidden = set(hidden_offer_codes(run)) if run is not None else set()
        for card in self.shop_mission_cards:
            code = card.get('code')
            concealed = code in hidden and not (run.mission_committed and run.selected_mission_code == code)
            mission = self._shop_mission(code) if code and not concealed else None
            card['faction_picker'].set_mission(
                mission, editable=card['launch_button'].instate(['!disabled']))
        return result

    def build_classic_shop_controls(self, parent):
        campaigns = [name for name in CAMPAIGN_FILTERS if name != 'All Campaigns']
        saved = self.config.get('classic_shop_campaign')
        self.classic_shop_var = tk.BooleanVar(self, value=bool(self.config.get('classic_shop', False)))
        self.classic_shop_campaign_var = tk.StringVar(
            self, value=saved if saved in campaigns else campaigns[0])
        frame = ttk.LabelFrame(parent, text='Shopmode Campaign Mode', padding=8)
        frame.grid(row=2, column=0, columnspan=2, sticky='ew', pady=(0, 12))
        frame.columnconfigure(1, weight=1)
        ttk.Checkbutton(frame, text='Play one campaign in story order (next run)',
                        variable=self.classic_shop_var,
                        command=self.save_classic_shop_options).grid(
                            row=0, column=0, columnspan=2, sticky='w')
        ttk.Label(frame, text='Campaign to play').grid(row=1, column=0, sticky='w', padx=(0, 12), pady=6)
        self.classic_shop_campaign_combo = ttk.Combobox(
            frame, values=campaigns, state='readonly',
            textvariable=self.classic_shop_campaign_var, width=28)
        self.classic_shop_campaign_combo.grid(row=1, column=1, sticky='ew', pady=6)
        self.classic_shop_campaign_combo.bind('<<ComboboxSelected>>', self.save_classic_shop_options)
        ttk.Label(frame, text=(
            'Play ALL missions in the selected campaign, one by one from start to finish in story order. '
            'The normal Shop stage limit does not apply to campaign runs. '
            'This changes only the missions and their order. Normal Shop Mode starting loadout, '
            'Ore, Gems, purchases, buffs, modifiers, victory rewards and defeat rules stay the same. '
            'Purchases and buffs carry between missions under the normal Shop rules. '
            'Optional 1v1 Skirmishes are included between story missions when enabled. '
            'Campaign selection applies only while this campaign mode is enabled. '
            'Advanced mission exclusions and build filters do not remove story missions. '
            'Applies to the next run; an active run keeps its saved mission pool.'
        ), style='Muted.TLabel', justify='left', wraplength=900).grid(
            row=2, column=0, columnspan=2, sticky='ew')
        self.classic_shop_length_var = tk.StringVar(self)
        ttk.Label(frame, textvariable=self.classic_shop_length_var, style='Muted.TLabel',
                  wraplength=900).grid(row=3, column=0, columnspan=2, sticky='ew', pady=(6, 0))
        self.refresh_classic_shop_summary()

    def next_shop_run_length(self):
        variable = getattr(self, 'classic_shop_var', None)
        if variable is None or not variable.get():
            return self.shop_config.run_length
        if not getattr(self, 'missions', None):
            return 0
        try:
            return len(self.classic_shop_order(self._shop_run_mission_pool(), ()))
        except ShopTransitionError:
            return 0

    def refresh_classic_shop_summary(self):
        if not hasattr(self, 'classic_shop_length_var'):
            return
        self.classic_shop_campaign_combo.configure(
            state='readonly' if self.classic_shop_var.get() else 'disabled')
        count = self.next_shop_run_length()
        if self.classic_shop_var.get():
            total = f' {count} total battles.' if count else ''
            self.classic_shop_length_var.set(
                'Campaign run: ALL missions, one by one, in story order.'
                + total + ' No stage cap. Enabled Skirmishes add extra battles.')
        else:
            self.classic_shop_length_var.set(
                f'Normal Shop run: {self.shop_config.run_length} stages. '
                'Missions are randomized across campaigns. Campaign selection and the Shop '
                'faction pool do not restrict these mission choices. Use Advanced to customize '
                'the pool (at least 10 missions; no maximum of 10). Enable Shopmode Campaign '
                'Mode for the entire selected campaign in story order.')
        if getattr(self, 'shop_run', None) is None and hasattr(self, 'shop_stage_var'):
            self.shop_stage_var.set(f'Stage — / {count}' if count else 'Campaign: ALL missions')


    def current_reward_settings(self):
        settings = dict(super().current_reward_settings())
        variable = getattr(self, 'include_skirmishes_var', None)
        settings['include_skirmishes'] = bool(variable.get() if variable is not None
                                             else self.config.get('include_skirmishes', False))
        return settings

    def save_classic_shop_options(self, _event=None):
        self.config['classic_shop'] = bool(self.classic_shop_var.get())
        self.config['classic_shop_campaign'] = self.classic_shop_campaign_var.get()
        save_config(self.config)
        if hasattr(self, 'shop_loadout_help_var'):
            self._refresh_shop_setup()
        self.refresh_classic_shop_summary()

    def settings_for_export(self):
        """Capture the checked Grid pool alongside the editable settings."""
        self.save_current_launcher_config()
        settings = deepcopy(self.config)
        if settings.get('progression_mode') != 'Grid Mode':
            settings.get('generation', {}).pop('included_mission_codes', None)
            return settings
        if self._shared_grid_pool_waits_for_skirmishes():
            from randomizer.skirmish_progression import mission_catalogue

            self._skirmish_catalogue = mission_catalogue(GAME_ROOT)
            self._skirmish_catalogue_complete = True
        settings['generation']['included_mission_codes'] = sorted({
            mission['code'].upper() for mission in self.filtered_missions_for_seed()
        })
        return settings

    def _shared_grid_pool_waits_for_skirmishes(self):
        return (
            self.include_skirmishes_var.get()
            and not getattr(self, '_skirmish_catalogue_complete', False)
            and not bool(getattr(self, 'coop_mode_var', None) and self.coop_mode_var.get())
            and not self.archipelago_run_active()
        )

    def _restore_shared_grid_missions(self):
        """Fold the exported selection into the editable mission exclusions."""
        generation = self.config.get('generation', {})
        included = generation.get('included_mission_codes')
        if (
            included is None or self.progression_mode_var.get() != 'Grid Mode'
            or not self.missions or self._shared_grid_pool_waits_for_skirmishes()
        ):
            return
        from randomizer.skirmish_progression import normalize_exclusions

        catalogue = getattr(self, '_skirmish_catalogue', ())
        included = normalize_exclusions(catalogue, included)
        available = normalize_exclusions(catalogue, {
            mission['code'].upper() for mission in self.filtered_missions_for_seed()
        })
        self.active_mission_exclusions().update(available - included)
        generation.pop('included_mission_codes')
        self.save_current_launcher_config()
        self.update_mission_goal_limit()
        self.redraw_mission_tree()
        self.refresh_active_advanced_view()

    def apply_portable_settings(self, config):
        result = super().apply_portable_settings(config)
        from randomizer.skirmish_progression import normalize_exclusions
        normalized = normalize_exclusions(getattr(self, '_skirmish_catalogue', ()), self.excluded_mission_codes)
        self.excluded_mission_codes.clear()
        self.excluded_mission_codes.update(normalized)
        self.include_skirmishes_var.set(bool(self.config.get('include_skirmishes', False)))
        self.classic_shop_var.set(bool(self.config.get('classic_shop', False)))
        campaign = self.config.get('classic_shop_campaign', CAMPAIGN_FILTERS[1])
        self.classic_shop_campaign_var.set(campaign if campaign in CAMPAIGN_FILTERS[1:] else CAMPAIGN_FILTERS[1])
        color = self.config.get('final_fortress_color', 'Default')
        self.fortress_color_var.set(color if color in self.fortress_color_values else 'Default')
        self.refresh_classic_shop_summary()
        self._request_skirmish_catalogue()
        self._restore_shared_grid_missions()
        return result

    def classic_shop_order(self, pool, modifiers):
        if not self.classic_shop_var.get():
            return ()
        if self.archipelago_run_active() or self.coop_mode_var.get():
            raise ShopTransitionError('Classic Shop requires a standalone campaign run')
        if not pool:
            raise ShopTransitionError('No campaign missions exist for Classic Shop')
        from randomizer.missions.catalogue import classic_mission_order
        story = [mission for mission in pool if not mission.get('skirmish')]
        order = classic_mission_order(story, len(story))
        skirmishes = iter(mission['code'] for mission in pool if mission.get('skirmish'))
        combined = []
        for index, code in enumerate(order, 1):
            combined.append(code)
            if index % 3 == 0 and index < len(order):
                extra = next(skirmishes, None)
                if extra:
                    combined.append(extra)
        return tuple(combined)

    def _shop_run_mission_pool(self, run=None):
        self._sync_skirmish_references(run)
        if run is None and getattr(self, 'classic_shop_var', None) and self.classic_shop_var.get():
            campaign = self.classic_shop_campaign_var.get()
            story_missions = [mission for mission in self.missions
                              if not mission.get('skirmish') and not mission.get('coop_name')
                              and not mission.get('challenge_name')
                              and mission.get('mission_category') != 'challenge']
            if campaign not in CAMPAIGN_FILTERS[1:]:
                raise ShopTransitionError('Choose a Classic Shop campaign')
            from . import _dependencies
            matches = (getattr(_dependencies, 'mission_matches_campaign_filter', None)
                       or getattr(_dependencies, 'mission_matches_campaign', None))
            if matches is not None:
                missions = [mission for mission in story_missions
                            if not mission.get('skirmish') and (campaign == CAMPAIGN_FILTERS[0] or matches(mission, campaign))]
                return self._with_skirmish_pool(missions, 'Shop Mode', campaign)
            from randomizer.missions.catalogue import normalize_faction
            missions = [mission for mission in story_missions
                        if not mission.get('skirmish') and not mission.get('coop_name') and (campaign == CAMPAIGN_FILTERS[0]
                            or normalize_faction(mission.get('side', '')) == campaign)]
            return self._with_skirmish_pool(missions, 'Shop Mode', campaign)
        missions = super()._shop_run_mission_pool(run)
        if run is not None:
            return missions
        return self._with_skirmish_pool(missions, 'Shop Mode', self.shop_campaign_filter())

    def build_fortress_color_control(self, title):
        from randomizer.skirmish import multiplayer_colors
        self.fortress_color_values = multiplayer_colors(GAME_ROOT)
        choices = ('Default', *self.fortress_color_values)
        selected = self.config.get('final_fortress_color', 'Default')
        self.fortress_color_var = tk.StringVar(self, value=selected if selected in choices else 'Default')
        row = ttk.Frame(title)
        row.grid(row=3, column=0, columnspan=3, sticky='w', pady=(6, 0))
        ttk.Label(row, text='Player color').pack(side='left', padx=(0, 8))
        combo = ttk.Combobox(row, state='readonly', values=choices,
                             textvariable=self.fortress_color_var, width=18)
        combo.pack(side='left')
        combo.bind('<<ComboboxSelected>>', self.save_fortress_color)

    def save_fortress_color(self, _event=None):
        self.config['final_fortress_color'] = self.fortress_color_var.get()
        save_config(self.config)

    def selected_fortress_color(self):
        return self.fortress_color_values.get(self.fortress_color_var.get())

    def initialize_skirmish_pool_settings(self):
        if not hasattr(self, 'include_skirmishes_var'):
            self.include_skirmishes_var = tk.BooleanVar(
                self, value=bool(self.config.get('include_skirmishes', False)))

    def build_skirmish_pool_control(self, parent, *, row, shop=False):
        from randomizer.ui.tooltips import WidgetTooltip
        self.initialize_skirmish_pool_settings()
        checkbox = ttk.Checkbutton(
            parent, text='Include 1v1 skirmish maps',
            variable=self.include_skirmishes_var,
            command=self.on_skirmish_pool_changed)
        checkbox.grid(row=row, column=0, columnspan=3, sticky='w', pady=(5, 0))
        checkbox._skirmish_pool_tooltip = WidgetTooltip(
            checkbox,
            'Adds one entry per installed map to the next Mission List, Shop, or Grid run. '
            'Each battle is one human versus one AI and uses the run’s unlocked units, '
            'powers, purchased buffs and normal reward rules. Choose your faction in the '
            'mission card or Details before each launch. Available in standalone '
            'Mission List/Shop/Grid runs. Existing runs keep their generated mission pool.')
        name = 'shop_include_skirmishes_check' if shop else 'include_skirmishes_check'
        setattr(self, name, checkbox)
        self.refresh_skirmish_pool_controls()

    def refresh_skirmish_pool_controls(self):
        catalogue = getattr(self, '_skirmish_catalogue', None)
        count = len({mission['scenario'] for mission in catalogue if mission.get('skirmish_eligible', True)}) if getattr(self, '_skirmish_catalogue_complete', False) else None
        text = 'Include 1v1 skirmish maps'
        if count is not None:
            text += f' ({count} installed)'
        for name in ('include_skirmishes_check', 'shop_include_skirmishes_check'):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.configure(text=text)

    def _request_skirmish_catalogue(self):
        """Read the full optional map pool only after an explicit opt-in."""
        if (not self.include_skirmishes_var.get()
                or getattr(self, '_skirmish_catalogue_complete', False)
                or not getattr(self, 'initial_load_complete', False)
                or bool(getattr(self, 'coop_mode_var', None) and self.coop_mode_var.get())
                or self.archipelago_run_active()):
            return False

        def loaded(catalogue):
            self._skirmish_catalogue = catalogue
            self._skirmish_catalogue_complete = True
            self._skirmish_catalogue_error = ''
            self.apply_missions(self.missions)
            self.refresh_active_advanced_view()

        def failed(exc, detail):
            from randomizer.core.diagnostics import event
            import logging
            self._skirmish_catalogue_error = str(exc)
            self.include_skirmishes_var.set(False)
            self.config['include_skirmishes'] = False
            self._restore_shared_grid_missions()
            save_config(self.config)
            self.update_mission_goal_limit()
            self.redraw_mission_tree()
            self.append_log(f'Optional skirmish maps could not load: {exc}. Campaign missions remain available.', error=True)
            event('skirmish_catalogue_failed', level=logging.ERROR, error=str(exc), traceback=detail)

        from randomizer.skirmish_progression import mission_catalogue, restore_saved_maps
        codes = self._skirmish_reference_codes(include_preview=False)
        self.run_in_background(
            'Loading optional skirmish maps...',
            'Reading one entry per map. Campaign missions and existing runs are preserved.',
            lambda: restore_saved_maps(GAME_ROOT, mission_catalogue(GAME_ROOT), codes), loaded, failed)
        return True

    def on_skirmish_pool_changed(self):
        self.config['include_skirmishes'] = bool(self.include_skirmishes_var.get())
        save_config(self.config)
        if self._request_skirmish_catalogue():
            return
        self.refresh_classic_shop_summary()
        self.refresh_skirmish_pool_controls()
        self.update_mission_goal_limit()
        self.redraw_mission_tree()
        self.refresh_active_advanced_view()
        self.append_log('Skirmish selection applies to the next Mission List/Shop/Grid run; existing runs keep their saved mission pool.')

    def load_missions(self, *, category=None, country=None, player_count=None):
        from randomizer.skirmish_progression import mission_catalogue, referenced_missions, restore_saved_maps
        # Startup supplies the category from Tk's main thread; reuse that
        # snapshot for the optional solo skirmish pool as well.
        category = category or self.selected_mission_category()
        missions = list(super().load_missions(
            category=category, country=country, player_count=player_count,
        ))
        self._skirmish_catalogue = ()
        self._skirmish_catalogue_complete = False
        self._skirmish_catalogue_error = ''
        if category != 'campaign':
            return missions
        enabled = bool(self.config.get('include_skirmishes', False))
        codes = self._skirmish_reference_codes(include_preview=False)
        if not enabled and not codes:
            return missions
        try:
            catalogue = mission_catalogue(GAME_ROOT, codes=None if enabled else codes)
            if enabled:
                catalogue = restore_saved_maps(GAME_ROOT, catalogue, codes)
        except (OSError, ValueError) as exc:
            from randomizer.core.diagnostics import event
            import logging
            self._skirmish_catalogue_error = str(exc)
            event('skirmish_catalogue_failed', level=logging.ERROR, error=str(exc))
            return missions
        self._skirmish_catalogue = catalogue
        self._skirmish_catalogue_complete = enabled
        return missions + referenced_missions(catalogue, codes)

    def apply_missions(self, missions):
        from randomizer.skirmish_progression import referenced_missions, normalize_exclusions
        catalogue = getattr(self, '_skirmish_catalogue', ())
        native = [mission for mission in missions if not mission.get('skirmish')]
        codes = self._skirmish_reference_codes()
        missions = native + referenced_missions(catalogue, codes)
        self._skirmish_reference_signature = (id(catalogue), tuple(sorted(codes)))
        excluded = self.excluded_mission_codes
        normalized = normalize_exclusions(catalogue, excluded)
        excluded.clear()
        excluded.update(normalized)
        result = super().apply_missions(missions)
        self._restore_shared_grid_missions()
        self.refresh_classic_shop_summary()
        self.refresh_skirmish_pool_controls()
        if getattr(self, '_skirmish_catalogue_error', ''):
            self.append_log('Optional skirmish catalogue unavailable: '
                            + self._skirmish_catalogue_error
                            + '. Campaign missions remain available.', error=True)
        return result


    def _with_skirmish_pool(self, missions, mode, campaign, *, apply_exclusions=True):
        from randomizer.skirmish_progression import select_pool
        from randomizer.missions.catalogue import normalize_faction
        catalogue = getattr(self, '_skirmish_catalogue', ())
        native = [mission for mission in missions if not mission.get('skirmish')]
        factions = {normalize_faction(mission.get('side', '')) for mission in native} - {''}
        if not factions and campaign != 'All Campaigns':
            from randomizer.missions import catalogue as mission_data
            resolver = getattr(mission_data, 'campaign_filter_factions', None)
            if resolver is not None:
                factions = set(resolver(campaign))
            else:
                resolver = getattr(mission_data, 'campaign_factions', None)
                if resolver is not None:
                    factions = set(resolver([mission for mission in self.missions
                                            if not mission.get('skirmish')], campaign))
                else:
                    faction = normalize_faction(campaign)
                    factions = {faction} if faction else set()
        # Shop faction pools and individual campaign selections can differ.
        if campaign in {'GDI', 'Nod', 'Allies', 'Soviet', 'Soviets', 'Yuri', 'Epsilon', 'Foehn'}:
            factions = {campaign}
        enabled = bool(self.include_skirmishes_var.get() and mode in ('Mission List', 'Shop Mode', 'Grid Mode')
                       and not self.coop_mode_var.get() and not self.archipelago_run_active())
        pool = select_pool(native, catalogue, enabled=enabled, factions=factions,
                           excluded=getattr(self, 'excluded_mission_codes', ()) if apply_exclusions else ())
        if apply_exclusions:
            self._skirmish_pool_lookup = {mission['code']: mission for mission in pool if mission.get('skirmish')}
            if not self.state:
                self._skirmish_preview_codes = set(self._skirmish_pool_lookup)
            if hasattr(self, '_mission_by_code'):
                self._mission_by_code = {mission['code']: mission for mission in self.missions}
                self._mission_by_code.update(self._skirmish_pool_lookup)
        return pool

    def filtered_missions_for_seed(self):
        missions = super().filtered_missions_for_seed()
        return self._with_skirmish_pool(missions, self.progression_mode_var.get(), self.campaign_var.get())

    def visible_missions(self):
        eligible = None if self.state else {mission['code'] for mission in self.filtered_missions_for_seed()}
        self._sync_skirmish_references()
        visible = super().visible_missions()
        if eligible is None:
            return visible
        return [(index, mission) for index, mission in visible
                if not mission.get('skirmish') or mission['code'] in eligible]

    def launch_mission_async(self, mission, *args, **kwargs):
        if getattr(self, '_skirmish_busy', False):
            self.append_log('Close the current Skirmish before launching a mission.', error=True)
            return
        if mission.get('skirmish'):
            return self.launch_progression_skirmish(mission)
        return super().launch_mission_async(mission, *args, **kwargs)

    def launch_final_fortress(self):
        if getattr(self, '_skirmish_busy', False):
            return
        return super().launch_final_fortress()

    def on_new_seed(self):
        if getattr(self, '_skirmish_busy', False):
            return
        return super().on_new_seed()

    def poll_hook_log(self):
        if getattr(self, '_skirmish_busy', False):
            return
        return super().poll_hook_log()

    def launch_progression_skirmish(self, mission):
        from randomizer.core.paths import DEBUG_LOG
        from randomizer.skirmish import GAME, multiplayer_colors, prepare_game, preload_player_country
        from randomizer.skirmish_progression import SkirmishResultWatch
        process = getattr(self, 'active_game_process', None)
        if process is not None and process.poll() is None:
            return
        from randomizer.skirmish_factions import selected_mission
        mission = selected_mission(mission, self.config.get('skirmish_factions', {}),
                                   reward_mode=self.active_reward_mode())
        if mission is None:
            messagebox.showwarning('Skirmish Faction Unavailable',
                                   'This Skirmish has no faction available in the active reward mode.',
                                   parent=self)
            return
        code, country = mission['code'], mission['skirmish_country']
        definition = deepcopy(mission['skirmish_map'])
        definition['path'] = str(GAME_ROOT / definition['path'])
        shop = self.shop_launch_active()
        if shop:
            run = self._shop_launch_run
            if not run.mission_committed or run.selected_mission_code != code:
                raise ShopTransitionError('Commit the offered Skirmish before launching')
        state = self.state
        if not shop and (not state or code not in state.get('mission_order', ())):
            messagebox.showwarning('Skirmish Locked', 'Generate a Mission List, Shop, or Grid run containing this Skirmish first.', parent=self)
            return
        if shop:
            from randomizer.shop.modifiers import hidden_offer_codes
            if code in hidden_offer_codes(run):
                from randomizer.ui.skirmish import choose_skirmish_faction
                mission = choose_skirmish_faction(self, mission)
                if mission is None:
                    self.finish_progression_launch_context()
                    return
                country = mission['skirmish_country']
        seed = str(self.active_launch_seed())
        rewards = deepcopy(self.launch_rewards_for_mission(code))
        settings = deepcopy(self.active_reward_settings())
        settings['_skirmish_reward_mode'] = self.active_reward_mode()
        settings['_skirmish_share_buffs'] = bool(self.share_chaos_role_buffs_enabled())
        settings['_skirmish_starter_units'] = list(self.active_starting_tier_one_unit_ids())
        settings['_skirmish_starter_defenses'] = list(self.active_starting_tier_one_defense_ids())
        settings['_skirmish_access'] = []
        if shop:
            from randomizer.shop.active import active_shop_tech_ids
            settings['_skirmish_access'] = sorted(active_shop_tech_ids(run))
        speed = self.get_selected_game_speed_value()
        randomize = self.randomize_unit_access_enabled()
        colors = multiplayer_colors(GAME_ROOT)
        color = colors.get(self.player_color_var.get(), next(iter(colors.values())))
        difficulty = self.get_selected_difficulty_value()
        if GAME == 'dta':
            difficulty = self.resolve_selected_mission_difficulty(mission).label
        else:
            difficulty = ('Easy', 'Normal', 'Hard')[max(0, min(2, int(difficulty)))]
        self._skirmish_busy = True
        self.active_hook = None
        self.active_mission_attempt = None
        outcome_applied = False

        def prepare():
            command = self.build_command()
            preparation = getattr(self, 'begin_direct_game_preparation', None)
            if preparation:
                preparation()
            else:
                self.disable_generated_rules_for_client()
                self.cleanup_generated_root_maps()
                from randomizer.maps.assets import claim_runtime_asset_lease
                claim_runtime_asset_lease()
            prepare_game(GAME_ROOT, definition, rewards, settings, country=country,
                         color=color, opponents=1, difficulty=difficulty,
                         seed=seed, game_speed=speed, randomize_access=randomize)
            art = getattr(self, 'prepare_direct_game_art', None)
            if art:
                art()
            preload_player_country(GAME_ROOT)
            return command

        def finish(command):
            try:
                if shop:
                    self.begin_shop_mission_interruption_watch()
                self._skirmish_watch = SkirmishResultWatch(DEBUG_LOG)
                spawn = getattr(self, 'spawn_game_process', None)
                if spawn:
                    process, _ = spawn(command)
                else:
                    import os
                    import subprocess
                    environment = os.environ.copy()
                    environment['WINEDLLOVERRIDES'] = ';'.join(filter(None,
                        (environment.get('WINEDLLOVERRIDES', ''), 'ddraw=n,b')))
                    process = subprocess.Popen(command, cwd=GAME_ROOT, env=environment,
                                               start_new_session=os.name != 'nt')
                self.active_game_process = process
                self.append_log(f'Started {mission["title"]}: one human versus one AI; normal progression applies.')
                self.after(1000, poll)
            except Exception as exc:
                failed(exc, str(exc))

        def same_run():
            if shop:
                current = self.shop_repository.load_run()
                return bool(current and current.run_id == run.run_id and current.stage == run.stage)
            return self.state is state and str(state.get('seed', '')) == seed

        def apply_outcome(result):
            nonlocal outcome_applied
            if outcome_applied or not same_run():
                return
            if shop and self.shop_mission_interruption_reason():
                result = None
            outcome_applied = True
            if result == 'victory':
                self.unlock_mission_check(code, 'victory', 'Verified 1v1 Skirmish victory')
            elif result == 'defeat':
                self.record_failed_mission_attempt(code, 'Verified Skirmish defeat')
            elif shop:
                self.record_interrupted_mission_attempt(code, 'Skirmish closed without a verified result')
            else:
                self.append_log('Skirmish closed without a verified result. Grid attempt remains retryable.')

        def cleanup():
            self._skirmish_busy = False
            self.active_game_process = None
            self._skirmish_watch = None
            if shop:
                self.finish_progression_launch_context()
            self.disable_generated_rules_for_client()
            self.refresh_progress_view()
            self.refresh_shop_mode()
            if getattr(self, '_close_after_game', False):
                self.close_launcher()

        def poll():
            running = self.active_game_process.poll() is None
            result = self._skirmish_watch.poll(final=not running)
            if result:
                apply_outcome(result)
            if running:
                self.after(1000, poll)
                return
            if not outcome_applied:
                apply_outcome(None)
            if self._skirmish_watch.error:
                self.append_log(self._skirmish_watch.error, error=True)
            cleanup()

        def failed(exc, detail):
            cleanup()
            self.append_log(detail, error=True)
            messagebox.showerror('Progression Skirmish', str(exc), parent=self)

        self.run_in_background('Preparing 1v1 Skirmish…', 'Applying run rules, unlocks and buffs.', prepare, finish, failed)
