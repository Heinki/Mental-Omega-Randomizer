"""Advanced reward-pool controls and setting dependencies."""

from randomizer.challenges.presentation import challenge_color_group
from randomizer.rewards.catalogue import (
    EXISTING_NORMALLY_UNCRUSHABLE_IDS,
    EXISTING_UNCRUSHABLE_IDS,
    REWARD_BY_BUFF_KEY,
)

from ._dependencies import (
    ARSENAL_MODE,
    ALWAYS_AVAILABLE_TECH_IDS,
    BUFF_TARGETS,
    BUFF_TYPES,
    CAMPAIGN_FILTERS,
    DEFAULT_REWARD_WEIGHT,
    FACTION_TILE_COLORS,
    GAME_ROOT,
    MAIN_REWARD_WEIGHT_TYPES,
    POWER_BUFF_WEIGHT_TYPES,
    REWARD_POOL,
    WidgetTooltip,
    custom_sidebar_preview,
    ensure_superweapon_cameos,
    ensure_unit_cameos,
    filter_missions_by_build_settings,
    clamp_reward_weight,
    linked_buff_variant_ids,
    log_event,
    logging,
    normalize_faction,
    reward_display_name,
    payload_buff_power_ids_for_unit,
    tk,
    tech_ids_for_rewards,
    traceback,
    UNIT_BUFF_WEIGHT_TYPES,
    buff_stack_limit,
    unit_display_label,
)

from tkinter import ttk

from randomizer.ui.showcase import draw_showcase_card, matches_search, scale_showcase_photo


class AdvancedSettingsController:

    ADVANCED_VIEW_KEYS = (
        'missions',
        'units',
        'powers',
        'unit_buffs',
        'power_buffs',
        'negative_buffs',
        'starting_unlocks',
    )

    def active_advanced_view_key(self):
        """Return the visible Advanced subpage without rendering hidden pages."""
        if (
            not hasattr(self, 'workspace_tabs')
            or not self.workspace_tabs.winfo_ismapped()
            or not hasattr(self, 'advanced_tab')
            or self.workspace_tabs.select() != str(self.advanced_tab)
            or not hasattr(self, 'advanced_notebook')
        ):
            return None
        try:
            index = self.advanced_notebook.index(
                self.advanced_notebook.select()
            )
        except tk.TclError:
            return None
        if 0 <= index < len(self.ADVANCED_VIEW_KEYS):
            return self.ADVANCED_VIEW_KEYS[index]
        return None

    def advanced_view_signature(self, key):
        """Describe controls that affect cards, without rebuilding the cards."""
        def values(item):
            if isinstance(item, tk.Variable):
                return item.get()
            if isinstance(item, dict):
                return tuple((name, values(value)) for name, value in sorted(item.items()))
            return None
        controls = tuple((name, values(value)) for name, value in sorted(self.__dict__.items())
                         if name.endswith(('_var', '_vars')))
        exclusions = tuple((name, repr(getattr(self, name, None))) for name in (
            'excluded_mission_codes', 'excluded_unit_access_ids', 'excluded_superweapon_ids',
            'excluded_unit_buff_types', 'excluded_power_buff_types', 'manual_starting_reward_names'))
        return (key, controls, exclusions, id(self.missions), len(self.missions),
                self.advanced_pool_column_counts.get(key), self.gameplay_settings_locked())

    def refresh_active_advanced_view(self):
        key = self.active_advanced_view_key()
        if key is None:
            return
        signature = self.advanced_view_signature(key)
        signatures = self.__dict__.setdefault('_advanced_view_signatures', {})
        if signatures.get(key) == signature:
            return
        # Only completed renders are reusable. A placeholder page must be
        # retried when its artwork arrives, even if it is currently hidden.
        signatures.pop(key, None)
        misses = self._cameo_loader.misses
        if key == 'starting_unlocks':
            self.refresh_starting_unlocks_view()
        elif key == 'negative_buffs':
            self.refresh_advanced_enemy_buff_controls()
        else:
            self.refresh_advanced_pool_views(key)
        if misses == self._cameo_loader.misses:
            signatures[key] = self.advanced_view_signature(key)

    def on_advanced_notebook_tab_changed(self, _event=None):
        if self.__dict__.get('_active_advanced_refresh_after_id') is not None:
            return

        def refresh():
            self._active_advanced_refresh_after_id = None
            self.refresh_active_advanced_view()

        # The cards are local. Only the artwork loader can require a wait.
        self._active_advanced_refresh_after_id = self.after_idle(refresh)

    def advanced_search_matches(self, pool_key, *values):
        variable = getattr(self, 'advanced_pool_search_vars', {}).get(pool_key)
        return matches_search(variable.get() if variable is not None else '', *values)

    def advanced_pool_view_matches(self, pool_key, entry):
        groups = self.advanced_pool_group_vars[pool_key]
        if pool_key == 'missions':
            campaign = groups['campaign'].get()
            return self.advanced_mission_matches_campaign(entry, campaign)
        faction, category = groups['faction'].get(), groups['category'].get()
        factions = entry.get('factions') or (entry.get('faction'),)
        return ((faction in ('all', '') or faction in factions)
                and (category in ('all', '') or category == entry.get('category')))

    def advanced_mission_matches_campaign(self, entry, campaign):
        return campaign == CAMPAIGN_FILTERS[0] or campaign == entry.get('campaign')

    def advanced_mission_entry(self, mission):
        return {
            'id': mission['code'].upper(),
            'label': mission.get('title') or mission['code'],
            'campaign': challenge_color_group(mission) or normalize_faction(mission.get('side', '')),
            'faction': challenge_color_group(mission) or normalize_faction(mission.get('side', '')),
            'mission_category': mission.get('mission_category'),
            'mission': mission,
            'special': bool(mission.get('operation')),
            'skirmish': bool(mission.get('skirmish')),
            'shop_mission': self.shop_mode_selected(),
        }

    def advanced_pool_search_entry(self, pool_key, entry):
        mission = entry.get('mission', {})
        return self.advanced_search_matches(
            pool_key, entry['id'], entry.get('label'), entry.get('faction'),
            entry.get('factions'), entry.get('category'), entry.get('campaign'),
            mission.get('side'), mission.get('scenario'), mission.get('operation'),
            entry.get('reward', {}).get('description'),
        )

    def schedule_advanced_pool_search_refresh(self, pool_key):
        refresh_ids = self.__dict__.setdefault(
            '_advanced_search_refresh_after_ids', {}
        )
        refresh_id = refresh_ids.get(pool_key)
        if refresh_id is not None:
            self.after_cancel(refresh_id)
        refresh_ids[pool_key] = self.after(
            180,
            lambda key=pool_key: self._refresh_advanced_pool_search(key),
        )

    def _refresh_advanced_pool_search(self, pool_key):
        self.__dict__.setdefault(
            '_advanced_search_refresh_after_ids', {}
        ).pop(pool_key, None)
        self.__dict__.setdefault('_advanced_view_signatures', {}).pop(pool_key, None)
        if self.active_advanced_view_key() == pool_key:
            self.refresh_active_advanced_view()
        canvas = self.advanced_pool_canvases.get(pool_key)
        if canvas is not None:
            canvas.yview_moveto(0)

    def on_advanced_tab_configure(self, event):
        wraplength = max(340, int(event.width or 0) - 32)
        if hasattr(self, 'advanced_pool_intro_label'):
            self.advanced_pool_intro_label.configure(wraplength=wraplength)
        if hasattr(self, 'advanced_pool_status_label'):
            self.advanced_pool_status_label.configure(wraplength=wraplength)
        if hasattr(self, 'advanced_buff_unit_label'):
            self.advanced_buff_unit_label.configure(
                wraplength=max(260, wraplength - 160)
            )
        if hasattr(self, 'advanced_power_buff_label'):
            self.advanced_power_buff_label.configure(
                wraplength=max(260, wraplength - 160)
            )

    def advanced_pool_column_count(self, pool_key):
        """Return card columns fitting current Advanced canvas width."""
        counts = getattr(self, 'advanced_pool_column_counts', {})
        if pool_key in counts:
            return max(1, int(counts[pool_key]))
        canvas = getattr(self, 'advanced_pool_canvases', {}).get(pool_key)
        width = canvas.winfo_width() if canvas is not None else 0
        card_span = (
            140 if pool_key in {'unit_buffs', 'power_buffs'} else 112
        )
        return max(1, int(width or card_span * 3) // card_span)

    def on_advanced_pool_canvas_configure(self, pool_key, width):
        """Reflow Advanced cards only when available column count changes."""
        card_span = (
            140 if pool_key in {'unit_buffs', 'power_buffs'} else 112
        )
        columns = max(1, int(width or 0) // card_span)
        counts = getattr(self, 'advanced_pool_column_counts', None)
        if counts is None:
            return
        if counts.get(pool_key) == columns:
            return
        counts[pool_key] = columns
        if not hasattr(self, 'advanced_pool_frames'):
            return
        if self.active_advanced_view_key() != pool_key:
            return
        self.on_advanced_notebook_tab_changed()

    def advanced_unit_pool_entries(self):
        """Return combat-unit access targets represented by the reward pool."""
        entries = {}
        for reward in REWARD_POOL:
            if reward.get('kind') in {'buff', 'superweapon'}:
                continue
            factions = tuple(reward.get('factions') or ('Other',))
            for unit_id in tech_ids_for_rewards([reward]):
                linked_ids = linked_buff_variant_ids(unit_id)
                unit_id = next(
                    (
                        candidate
                        for candidate in linked_ids
                        if not BUFF_TARGETS.get(candidate, {}).get('linked_buff_source')
                    ),
                    unit_id,
                )
                target = BUFF_TARGETS.get(unit_id, {})
                if target.get('category') not in {
                    'infantry', 'units', 'aircraft', 'defenses',
                    'special_buildings',
                }:
                    continue
                entry = entries.setdefault(unit_id, {
                    'id': unit_id,
                    'label': unit_display_label(unit_id),
                    'faction': factions[0],
                    'category': target.get('category'),
                    'special_reward': False,
                })
                entry['special_reward'] = bool(
                    entry['special_reward']
                    or reward.get('special_reward')
                    or target.get('special_reward')
                )
        faction_rank = {
            'Allies': 0, 'Soviets': 1, 'Epsilon': 2, 'Foehn': 3,
            'Neutral': 4, 'Other': 5,
        }
        return sorted(
            entries.values(),
            key=lambda entry: (
                faction_rank.get(entry['faction'], 4),
                entry['label'].casefold(),
                entry['id'],
            ),
        )

    def advanced_buff_unit_entries(self):
        """Return units that can receive at least one configured buff reward."""
        entries = {}
        for reward in REWARD_POOL:
            if reward.get('kind') != 'buff' or not reward.get('unit'):
                continue
            unit_id = str(reward['unit']).upper()
            target = BUFF_TARGETS.get(unit_id, {})
            if target.get('category') not in {
                'infantry', 'units', 'aircraft', 'defenses', 'special_buildings',
            }:
                continue
            entry = entries.setdefault(unit_id, {
                'id': unit_id,
                'label': unit_display_label(unit_id),
                'faction': self.unit_faction(unit_id),
                'buff_types': set(),
            })
            entry['buff_types'].add(str(reward.get('buff_type') or ''))
        faction_rank = {
            'Allies': 0, 'Soviets': 1, 'Epsilon': 2, 'Foehn': 3,
            'Neutral': 4, 'Other': 5,
        }
        return sorted(
            entries.values(),
            key=lambda entry: (
                faction_rank.get(entry['faction'], 4),
                entry['label'].casefold(),
                entry['id'],
            ),
        )

    def advanced_buff_unit_is_visible(self, entry, included_only=True):
        unit_id = entry['id']
        if (
            not self.include_special_buildings_var.get()
            and BUFF_TARGETS.get(unit_id, {}).get('category') == 'special_buildings'
        ):
            return False
        if (
            not self.include_special_rewards_var.get()
            and BUFF_TARGETS.get(unit_id, {}).get('special_reward')
        ):
            return False
        if (
            included_only
            and unit_id not in ALWAYS_AVAILABLE_TECH_IDS
            and linked_buff_variant_ids(unit_id).intersection(
                self.excluded_unit_access_ids
            )
        ):
            return False
        payload_power_ids = payload_buff_power_ids_for_unit(unit_id)
        if (
            included_only
            and payload_power_ids
            and payload_power_ids.issubset(self.excluded_superweapon_ids)
        ):
            return False
        selected_campaign = self.campaign_var.get()
        if self.reward_mode_var.get() == ARSENAL_MODE:
            selected_factions = {
                faction for faction, variable in self.arsenal_faction_vars.items()
                if variable.get()
            }
            return (
                entry.get('faction') == 'Neutral'
                or entry.get('faction') in selected_factions
            )
        return (
            selected_campaign == CAMPAIGN_FILTERS[0]
            or entry.get('faction') == 'Neutral'
            or entry.get('faction') == selected_campaign
        )

    def draw_advanced_buff_unit_card(self, parent, row, column, entry, photo=None):
        unit_id = entry['id']
        selected = unit_id == self.advanced_buff_unit_id
        possible = set(entry['buff_types'])
        excluded = self.excluded_unit_buff_types.get(unit_id, set())
        enabled_count = len(possible - excluded)
        border = '#73d673' if selected else '#4d92d8'
        card = tk.Canvas(
            parent, width=130, height=112, highlightthickness=3 if selected else 2,
            highlightbackground=border, highlightcolor=border,
            background=FACTION_TILE_COLORS.get(entry.get('faction'), '#315b82'),
            cursor='hand2',
        )
        card.grid(row=row, column=column, padx=4, pady=4, sticky='nw')
        if photo is not None:
            card.create_image(65, 35, image=photo, anchor='center')
        else:
            card.create_text(
                65, 35, text=entry.get('faction') or '?', fill='#ffffff',
                font=('Segoe UI', 10, 'bold'), width=122, justify='center',
            )
        card.create_rectangle(0, 72, 130, 112, fill='#151a20', outline='')
        card.create_text(
            65, 87, text=entry['label'], fill='#ffffff',
            font=('Segoe UI', 9, 'bold'), width=122, justify='center',
        )
        card.create_text(
            65, 105, text=f'{enabled_count}/{len(possible)} buffs',
            fill='#73d673' if enabled_count else '#aeb4bb',
            font=('Segoe UI', 8), width=122, justify='center',
        )
        card.bind(
            '<Button-1>',
            lambda _event, item_id=unit_id: self.select_advanced_buff_unit(item_id),
        )
        card.bind(
            '<MouseWheel>',
            lambda event, target=self.advanced_pool_canvases['unit_buffs']: (
                self.on_unlock_mousewheel(event, target)
            ),
        )
        WidgetTooltip(
            card,
            f'{entry["label"]} ({unit_id})\n{enabled_count} of {len(possible)} buff types enabled',
        )

    def refresh_advanced_buff_view(self):
        if 'unit_buffs' not in getattr(self, 'advanced_pool_frames', {}):
            return
        frame = self.advanced_pool_frames['unit_buffs']
        for child in frame.winfo_children():
            child.destroy()
        entries = [
            entry for entry in self.advanced_buff_unit_entries()
            if self.advanced_buff_unit_is_visible(entry)
        ]
        buff_labels = {
            definition['id']: (
                definition.get('name'), definition.get('setting_label')
            )
            for definition in BUFF_TYPES
        }
        entries = [
            entry for entry in entries
            if self.advanced_search_matches(
                'unit_buffs',
                entry.get('id'),
                entry.get('label'),
                entry.get('faction'),
                entry.get('buff_types'),
                *(
                    label
                    for buff_id in entry.get('buff_types', ())
                    for label in buff_labels.get(buff_id, ())
                ),
            )
        ]
        if not entries:
            self.advanced_buff_unit_id = ''
        elif self.advanced_buff_unit_id not in {entry['id'] for entry in entries}:
            self.advanced_buff_unit_id = entries[0]['id']

        cameo_paths = getattr(self, 'advanced_unit_cameo_paths', {}) or {}
        missing_ids = [entry['id'] for entry in entries if entry['id'] not in cameo_paths]
        if missing_ids:
            try:
                cameo_paths.update(ensure_unit_cameos(missing_ids))
            except Exception:
                log_event(
                    'advanced_buff_cameos_failed', level=logging.ERROR,
                    traceback=traceback.format_exc(),
                )
            self.advanced_unit_cameo_paths = cameo_paths
        columns = self.advanced_pool_column_count('unit_buffs')
        for index, entry in enumerate(entries):
            photo = self.advanced_pool_photo(
                f'unit:{entry["id"]}', cameo_paths.get(entry['id'])
            )
            if photo is not None:
                large_key = f'advanced:buff-large:{entry["id"]}'
                large_photo = self.advanced_pool_images.get(large_key)
                if large_photo is None:
                    large_photo = photo.zoom(6, 6).subsample(5, 5)
                    self.advanced_pool_images[large_key] = large_photo
                photo = large_photo
            self.draw_advanced_buff_unit_card(
                frame, index // columns, index % columns, entry, photo
            )
        self.refresh_advanced_buff_controls(entries)

    def refresh_advanced_buff_controls(self, entries=None):
        if not hasattr(self, 'advanced_unit_buff_vars'):
            return
        all_entries = self.advanced_buff_unit_entries()
        if entries is None:
            entries = [
                entry for entry in all_entries
                if self.advanced_buff_unit_is_visible(entry)
            ]
        bulk_entries = [
            entry for entry in all_entries
            if self.advanced_buff_unit_is_visible(entry, included_only=False)
        ]
        selected = next(
            (entry for entry in entries if entry['id'] == self.advanced_buff_unit_id),
            None,
        )
        possible = set(selected['buff_types']) if selected else set()
        locked = self.gameplay_settings_locked()
        excluded = self.excluded_unit_buff_types.get(
            self.advanced_buff_unit_id, set()
        )
        enabled_count = len(possible - excluded)
        self.advanced_buff_unit_label.configure(
            text=(
                f'{selected["label"]}: {enabled_count}/{len(possible)} eligible buff types enabled.'
                if selected else 'No included buffable units in this campaign.'
            )
        )
        for buff_id, check in self.advanced_unit_buff_checks.items():
            base_text = self.advanced_unit_buff_base_text[buff_id]
            reward = REWARD_BY_BUFF_KEY.get((self.advanced_buff_unit_id, buff_id))
            limit = buff_stack_limit(reward) if reward else None
            limit_text = (
                f'max {limit} stack' + ('s' if limit != 1 else '')
                if limit is not None
                else 'no limit'
            )
            status, explanation = self.unit_resistance_display(
                self.advanced_buff_unit_id, buff_id, buff_id in possible
            ) if selected else ('', '')
            suffix = limit_text if buff_id in possible else status
            check.configure(text=f'{base_text} ({suffix})' if suffix else base_text)
            tooltip = self.advanced_unit_buff_tooltips[buff_id]
            tooltip_text = explanation or (
                reward.get('description', '') if reward and buff_id in possible else ''
            )
            if tooltip_text != tooltip.text:
                tooltip.hide()
                tooltip.text = tooltip_text
            self.advanced_unit_buff_vars[buff_id].set(
                buff_id in possible and buff_id not in excluded
            )
            check.configure(state='normal' if buff_id in possible and not locked else 'disabled')
            bulk_state = self.advanced_unit_bulk_buff_state(buff_id, bulk_entries)
            self.advanced_unit_bulk_buff_vars[buff_id].set(bulk_state)
            self.advanced_unit_bulk_buff_combos[buff_id].configure(
                state=(
                    'disabled'
                    if bulk_state == 'Unavailable'
                    or locked
                    else 'readonly'
                )
            )

    @staticmethod
    def unit_resistance_display(unit_id, buff_id, eligible):
        if buff_id == 'psychic_resistance':
            native = BUFF_TARGETS.get(unit_id, {}).get('native_psionic_immunity')
            if eligible:
                if native:
                    return '', 'This unit has native psionic immunity. The reward protects its vulnerable alternate form.'
                return '', 'This reward protects against ordinary mind control and berserk attacks.'
            if native:
                return 'built in', 'This unit has native psionic immunity.'
            return 'ineligible', 'This unit has no Psychic Resistance reward in the current catalogue.'
        if buff_id == 'unstoppable_infantry':
            if eligible and unit_id in EXISTING_NORMALLY_UNCRUSHABLE_IDS:
                return '', 'This infantry already resists ordinary crushing. The reward also protects it from OmniCrushers.'
            if eligible:
                return '', 'This reward protects infantry from ordinary crushers and OmniCrushers.'
            if unit_id in EXISTING_UNCRUSHABLE_IDS:
                return 'built in', 'This unit already resists ordinary crushers and OmniCrushers.'
            if BUFF_TARGETS.get(unit_id, {}).get('category') != 'infantry':
                return 'infantry only', 'Crush resistance is an infantry reward.'
            return 'ineligible', 'The selected infantry has no crush resistance reward.'
        if buff_id in {'emp_shielding', 'toxic_adaptation'}:
            target = BUFF_TARGETS.get(unit_id, {})
            if buff_id in target.get('native_protection_buffs', ()):
                kind = 'EMP' if buff_id == 'emp_shielding' else 'radiation'
                if eligible:
                    return '', f'This reward protects the vulnerable alternate form from {kind}.'
                return 'built in', f'This unit is already immune to {kind}.'
        return '', ''

    def advanced_unit_bulk_buff_state(self, buff_id, entries):
        states = [
            buff_id not in self.excluded_unit_buff_types.get(
                entry['id'], set()
            )
            for entry in entries
            if buff_id in entry['buff_types']
        ]
        if not states:
            return 'Unavailable'
        if all(states):
            return 'Enabled'
        if any(states):
            return 'Mixed'
        return 'Disabled'

    def select_advanced_buff_unit(self, unit_id):
        self.advanced_buff_unit_id = str(unit_id).upper()
        self.refresh_advanced_buff_view()

    def on_advanced_unit_buff_changed(self, buff_id):
        if self.gameplay_settings_locked():
            return
        unit_id = self.advanced_buff_unit_id
        if not unit_id:
            return
        excluded = self.excluded_unit_buff_types.setdefault(unit_id, set())
        if self.advanced_unit_buff_vars[buff_id].get():
            excluded.discard(buff_id)
        else:
            excluded.add(buff_id)
        if not excluded:
            self.excluded_unit_buff_types.pop(unit_id, None)
        self.save_current_launcher_config()
        self.refresh_advanced_buff_view()

    def set_advanced_unit_buffs(self, include):
        if self.gameplay_settings_locked():
            return
        unit_id = self.advanced_buff_unit_id
        if not unit_id:
            return
        entry = next(
            (item for item in self.advanced_buff_unit_entries() if item['id'] == unit_id),
            None,
        )
        if not entry:
            return
        if include:
            self.excluded_unit_buff_types.pop(unit_id, None)
        else:
            self.excluded_unit_buff_types[unit_id] = set(entry['buff_types'])
        self.save_current_launcher_config()
        self.refresh_advanced_buff_view()

    def set_all_advanced_unit_buff_type(self, buff_id, include):
        """Set one per-unit buff switch for every applicable scoped target."""
        if self.gameplay_settings_locked():
            return
        changed = False
        for entry in self.advanced_buff_unit_entries():
            if (
                buff_id not in entry['buff_types']
                or not self.advanced_buff_unit_is_visible(
                    entry, included_only=False
                )
            ):
                continue
            excluded = self.excluded_unit_buff_types.setdefault(
                entry['id'], set()
            )
            if include:
                changed = changed or buff_id in excluded
                excluded.discard(buff_id)
                if not excluded:
                    self.excluded_unit_buff_types.pop(entry['id'], None)
            else:
                changed = changed or buff_id not in excluded
                excluded.add(buff_id)
        if not changed:
            return
        self.save_current_launcher_config()
        self.refresh_advanced_buff_view()

    def advanced_power_pool_entries(self):
        entries = {}
        for reward in REWARD_POOL:
            if reward.get('kind') != 'superweapon' or not reward.get('superweapon'):
                continue
            factions = tuple(reward.get('factions') or ('Other',))
            if len(factions) != 1:
                continue
            power_id = str(reward['superweapon']).upper()
            entries.setdefault(power_id, {
                'id': power_id,
                'label': reward_display_name(reward),
                'faction': factions[0],
                'category': reward.get('power_category', 'offensive'),
                'reward': reward,
            })
        faction_rank = {'Allies': 0, 'Soviets': 1, 'Epsilon': 2, 'Foehn': 3, 'Other': 4}
        return sorted(
            entries.values(),
            key=lambda entry: (
                faction_rank.get(entry['faction'], 4),
                entry['label'].casefold(),
            ),
        )

    def power_reward_category_variable(self, category):
        return {
            'offensive': self.include_superweapon_rewards_var,
            'secondary': self.include_secondary_superweapon_rewards_var,
            'aid': self.include_aid_power_rewards_var,
        }.get(category)

    def enable_power_reward_categories(self, power_ids):
        """Make an explicit power selection eligible for reward generation."""
        if getattr(self, 'coop_enabled', lambda: False)():
            return
        power_ids = {str(power_id).upper() for power_id in power_ids}
        changed = False
        for entry in self.advanced_power_pool_entries():
            if entry['id'] in power_ids:
                variable = self.power_reward_category_variable(entry['category'])
                if variable is not None and not variable.get():
                    variable.set(True)
                    changed = True
        if changed:
            self.refresh_setting_states()

    def advanced_pool_photo(self, key, path):
        if not path:
            return None
        cache_key = f'advanced:{key}'
        if cache_key in self.advanced_pool_images:
            return self.advanced_pool_images[cache_key]
        try:
            photo = tk.PhotoImage(file=str(path))
            photo = scale_showcase_photo(photo)
        except (OSError, tk.TclError):
            return None
        self.advanced_pool_images[cache_key] = photo
        return photo

    def draw_advanced_pool_card(self, parent, row, column, entry, pool_key, photo=None):
        excluded_sets = {
            'missions': self.active_mission_exclusions(),
            'units': self.excluded_unit_access_ids,
            'powers': self.excluded_superweapon_ids,
        }
        excluded = entry['id'] in excluded_sets[pool_key]
        category_variable = (
            self.power_reward_category_variable(entry['category'])
            if pool_key == 'powers'
            else None
        )
        category_disabled = (
            category_variable is not None and not category_variable.get()
        )
        card = draw_showcase_card(
            parent, row, column, entry, photo=photo, excluded=excluded,
            disabled=category_disabled,
            command=lambda key=pool_key, item_id=entry['id']: (
                self.toggle_advanced_pool_entry(key, item_id)
            ),
        )
        card.bind(
            '<MouseWheel>',
            lambda event, target=self.advanced_pool_canvases[pool_key]: (
                self.on_unlock_mousewheel(event, target)
            ),
        )
        status = 'Excluded from next seeds' if excluded else 'Included in next seeds'
        if category_disabled:
            status = 'Reward category disabled. Click to enable this power category and include this power.'
        WidgetTooltip(card, f'{entry["label"]} ({entry["id"]})\n{status}')

    def refresh_advanced_pool_views(self, pool_key=None):
        if not hasattr(self, 'advanced_pool_frames'):
            return
        active_key = self.active_advanced_view_key()
        requested = {
            key for key in (
                {active_key} if pool_key is None else {pool_key}
            )
            if key in self.advanced_pool_frames
        }
        for key, frame in self.advanced_pool_frames.items():
            if key not in requested:
                continue
            for child in frame.winfo_children():
                child.destroy()

        selected_campaign = self.campaign_var.get()
        arsenal_mode = self.reward_mode_var.get() == ARSENAL_MODE
        arsenal_factions = {
            faction for faction, variable in self.arsenal_faction_vars.items()
            if variable.get()
        }

        def visible_for_campaign(entry):
            if arsenal_mode:
                return (
                    entry.get('faction') == 'Neutral'
                    or entry.get('faction') in arsenal_factions
                )
            return (
                selected_campaign == CAMPAIGN_FILTERS[0]
                or entry.get('faction') == 'Neutral'
                or entry.get('faction') == selected_campaign
            )

        campaign_missions = (self._shop_campaign_missions(CAMPAIGN_FILTERS[0])
                             if self.shop_mode_selected() else
                             self.mission_pool_candidates(apply_exclusions=False))
        campaign_missions = self.advanced_skirmish_missions(campaign_missions)
        visible_missions = filter_missions_by_build_settings(
            campaign_missions,
            include_true_no_build=self.include_no_build_missions_var.get(),
            include_no_build_production=(
                self.include_no_build_production_missions_var.get()
            ),
            include_operation_missions=self.include_operation_missions_var.get(),
        )
        mission_entries = [self.advanced_mission_entry(mission) for mission in visible_missions]
        displayed_missions = [
            entry['mission'] for entry in mission_entries
            if self.advanced_pool_view_matches('missions', entry)
            and self.advanced_pool_search_entry('missions', entry)
        ]
        if 'missions' in requested:
            mission_frame = self.advanced_pool_frames['missions']
            # Limit live Tk widgets even for large custom-map installations.
            page_size = 100
            page_codes = tuple(mission['code'] for mission in displayed_missions)
            if page_codes != getattr(self, '_advanced_mission_page_codes', None):
                self._advanced_mission_page_codes = page_codes
                self._advanced_mission_page = 0
            page_count = max(1, (len(displayed_missions) + page_size - 1) // page_size)
            page = max(0, min(getattr(self, '_advanced_mission_page', 0), page_count - 1))
            self._advanced_mission_page = page
            first = page * page_size
            page_missions = displayed_missions[first:first + page_size]

            def change_page(index):
                self._advanced_mission_page = index
                self.refresh_advanced_pool_views('missions')
                canvas = getattr(self, 'advanced_pool_canvases', {}).get('missions')
                if canvas is not None:
                    canvas.yview_moveto(0)

            def page_controls(row):
                toolbar = ttk.Frame(mission_frame)
                toolbar.grid(row=row, column=0, columnspan=mission_columns, sticky='ew', pady=5)
                ttk.Button(toolbar, text='Previous', state='normal' if page else 'disabled',
                           command=lambda: change_page(page - 1)).pack(side='left')
                ttk.Label(toolbar, text=(f'Page {page + 1}/{page_count} — '
                          f'{len(displayed_missions)} missions; at most {page_size} cards per page')).pack(side='left', padx=10)
                ttk.Button(toolbar, text='Next', state='normal' if page + 1 < page_count else 'disabled',
                           command=lambda: change_page(page + 1)).pack(side='left')

            mission_icons = {}
            for faction in ('Allies', 'Soviets', 'Epsilon', 'Foehn'):
                path = GAME_ROOT / 'Resources' / f'{faction}icon.png'
                mission_icons[faction] = self.advanced_pool_photo(
                    f'mission:{faction}', path
                )
            mission_columns = self.advanced_pool_column_count('missions')
            token = object()
            self._advanced_mission_render_token = token
            page_controls(0)
            if page_count > 1:
                page_controls((len(page_missions) + mission_columns - 1) // mission_columns + 1)
            pending = iter(enumerate(page_missions))

            def render_mission_batch():
                if self._advanced_mission_render_token is not token or not mission_frame.winfo_exists():
                    return
                if self.active_advanced_view_key() != 'missions':
                    self.__dict__.setdefault('_advanced_view_signatures', {}).pop('missions', None)
                    return
                for _ in range(24):
                    try:
                        index, mission = next(pending)
                    except StopIteration:
                        return
                    faction = challenge_color_group(mission) or normalize_faction(
                        mission.get('side', '')
                    )
                    self.draw_advanced_pool_card(
                        mission_frame,
                        index // mission_columns + 1,
                        index % mission_columns,
                        {
                            'id': mission['code'].upper(),
                            'label': mission.get('title') or mission['code'],
                            'faction': faction,
                        },
                        'missions',
                        mission_icons.get(faction),
                    )
                self.after(1, render_mission_batch)

            render_mission_batch()

        all_unit_entries = self.advanced_unit_pool_entries()
        unit_entries = [
            entry for entry in all_unit_entries
            if visible_for_campaign(entry)
            and (
                self.include_special_buildings_var.get()
                or BUFF_TARGETS.get(entry['id'], {}).get('category')
                != 'special_buildings'
            )
            and (
                self.include_special_rewards_var.get()
                or not entry.get('special_reward')
            )
        ]
        displayed_unit_entries = [
            entry for entry in unit_entries
            if self.advanced_pool_view_matches('units', entry)
            and self.advanced_pool_search_entry('units', entry)
        ]
        if 'units' in requested:
            unit_ids = [entry['id'] for entry in displayed_unit_entries]
            cameo_paths = dict(
                getattr(self, 'advanced_unit_cameo_paths', {}) or {}
            )
            missing_unit_ids = [
                unit_id for unit_id in unit_ids if unit_id not in cameo_paths
            ]
            if missing_unit_ids:
                try:
                    cameo_paths.update(ensure_unit_cameos(missing_unit_ids))
                except Exception:
                    log_event(
                        'advanced_pool_cameos_failed',
                        level=logging.ERROR,
                        traceback=traceback.format_exc(),
                    )
            self.advanced_unit_cameo_paths = cameo_paths
            unit_frame = self.advanced_pool_frames['units']
            unit_columns = self.advanced_pool_column_count('units')
            for index, entry in enumerate(displayed_unit_entries):
                photo = self.advanced_pool_photo(
                    f'unit:{entry["id"]}', cameo_paths.get(entry['id'])
                )
                self.draw_advanced_pool_card(
                    unit_frame,
                    index // unit_columns,
                    index % unit_columns,
                    entry,
                    'units',
                    photo,
                )

        all_power_entries = self.advanced_power_pool_entries()
        power_entries = [
            entry for entry in all_power_entries
            if visible_for_campaign(entry)
            and (
                self.include_special_rewards_var.get()
                or not entry['reward'].get('special_reward')
            )
        ]
        displayed_power_entries = [
            entry for entry in power_entries
            if self.advanced_pool_view_matches('powers', entry)
            and self.advanced_pool_search_entry('powers', entry)
        ]
        if 'powers' in requested:
            normal_power_ids = [
                entry['reward'].get('cameo_superweapon', entry['id'])
                for entry in displayed_power_entries
                if not entry['reward'].get('superweapon_sidebar_image')
            ]
            try:
                power_paths = ensure_superweapon_cameos(normal_power_ids)
            except Exception:
                power_paths = {}
                log_event(
                    'advanced_pool_power_cameos_failed',
                    level=logging.ERROR,
                    traceback=traceback.format_exc(),
                )
            self.advanced_power_cameo_paths = power_paths
            power_frame = self.advanced_pool_frames['powers']
            power_columns = self.advanced_pool_column_count('powers')
            for index, entry in enumerate(displayed_power_entries):
                reward = entry['reward']
                asset_name = reward.get('superweapon_sidebar_image')
                if asset_name:
                    try:
                        path = custom_sidebar_preview(asset_name)
                    except Exception:
                        path = None
                else:
                    path = power_paths.get(
                        str(
                            reward.get('cameo_superweapon', entry['id'])
                        ).upper()
                    )
                photo = self.advanced_pool_photo(
                    f'power:{entry["id"]}', path
                )
                self.draw_advanced_pool_card(
                    power_frame,
                    index // power_columns,
                    index % power_columns,
                    entry,
                    'powers',
                    photo,
                )

        if 'unit_buffs' in requested:
            self.refresh_advanced_buff_view()
        if 'power_buffs' in requested:
            self.refresh_advanced_power_buff_view()
        if pool_key is not None:
            return

        included_missions = len(visible_missions) - len(
            {mission['code'].upper() for mission in visible_missions}
            & self.active_mission_exclusions()
        )
        visible_unit_ids = {entry['id'] for entry in unit_entries}
        included_units = len(visible_unit_ids - self.excluded_unit_access_ids)
        visible_power_ids = {entry['id'] for entry in power_entries}
        included_powers = len(visible_power_ids - self.excluded_superweapon_ids)
        self.advanced_pool_status_label.configure(
            text=(
                f'{"Regular Shop: all campaigns" if self.shop_mode_selected() else ARSENAL_MODE if arsenal_mode else selected_campaign}: '
                f'missions {included_missions}/{len(visible_missions)}, '
                f'units/buildings {included_units}/{len(visible_unit_ids)}, '
                f'superpowers {included_powers}/{len(visible_power_ids)} included'
                + (
                    ' | Shop Mode requires at least 10 missions (no maximum of 10).'
                    if self.shop_mode_selected() and included_missions < 10
                    else ' | Warning: exactly 10 missions selected; repeats possible.'
                    if self.shop_mode_selected() and included_missions == 10
                    else ''
                )
            )
        )
        self.refresh_access_limit_controls()

    def toggle_advanced_pool_entry(self, pool_key, item_id):
        if self.gameplay_settings_locked():
            return
        target = {
            'missions': self.active_mission_exclusions(),
            'units': self.excluded_unit_access_ids,
            'powers': self.excluded_superweapon_ids,
        }[pool_key]
        item_id = str(item_id).upper()
        category_variable = next((
            self.power_reward_category_variable(entry['category'])
            for entry in self.advanced_power_pool_entries() if entry['id'] == item_id
        ), None) if pool_key == 'powers' else None
        if category_variable is not None and not category_variable.get():
            target.discard(item_id)
            self.enable_power_reward_categories((item_id,))
        elif item_id in target:
            target.remove(item_id)
        else:
            target.add(item_id)
        self.save_current_launcher_config()
        self.update_mission_goal_limit()
        self.refresh_advanced_pool_views()

    def set_advanced_pool_all(self, pool_key, include):
        if self.gameplay_settings_locked():
            return
        entries, target = self.advanced_pool_bulk_entries(pool_key)
        all_ids = {
            entry['id']
            for entry in entries
            if self.advanced_pool_entry_is_visible(entry, pool_key)
            and self.advanced_pool_search_entry(pool_key, entry)
            and self.advanced_pool_view_matches(pool_key, entry)
        }
        if include:
            target.difference_update(all_ids)
            if pool_key == 'powers':
                self.enable_power_reward_categories(all_ids)
        else:
            target.update(all_ids)
        self.save_current_launcher_config()
        self.update_mission_goal_limit()
        self.refresh_advanced_pool_views()

    def advanced_pool_bulk_entries(self, pool_key):
        """Return currently eligible entries and their existing exclusion set."""
        if pool_key == 'missions':
            entries = [
                self.advanced_mission_entry(mission)
                for mission in filter_missions_by_build_settings(
                    (self._shop_campaign_missions(CAMPAIGN_FILTERS[0])
                     if self.shop_mode_selected() else
                     self.mission_pool_candidates(apply_exclusions=False)),
                    include_true_no_build=self.include_no_build_missions_var.get(),
                    include_no_build_production=(
                        self.include_no_build_production_missions_var.get()
                    ),
                    include_operation_missions=(
                        self.include_operation_missions_var.get()
                    ),
                )
            ]
            return entries, self.active_mission_exclusions()
        if pool_key == 'units':
            entries = [
                {
                    **entry,
                    'special': bool(entry.get('special_reward')),
                }
                for entry in self.advanced_unit_pool_entries()
                if (
                    self.include_special_buildings_var.get()
                    or BUFF_TARGETS.get(entry['id'], {}).get('category')
                    != 'special_buildings'
                )
                and (
                    self.include_special_rewards_var.get()
                    or not entry.get('special_reward')
                )
            ]
            return entries, self.excluded_unit_access_ids

        entries = [
            {
                **entry,
                'special': bool(entry['reward'].get('special_reward')),
            }
            for entry in self.advanced_power_pool_entries()
            if (
                self.include_special_rewards_var.get()
                or not entry['reward'].get('special_reward')
            )
        ]
        return entries, self.excluded_superweapon_ids

    def advanced_pool_group_choices(self, pool_key):
        """Build faction/category bulk choices from current catalogue metadata."""
        if pool_key == 'units':
            entries = self.advanced_unit_pool_entries()
            category_labels = {
                'infantry': 'Infantry',
                'units': 'Vehicles / Naval',
                'aircraft': 'Aircraft',
                'defenses': 'Defenses',
                'special_buildings': 'Special Buildings',
            }
        else:
            entries = self.advanced_power_pool_entries()
            category_labels = {
                'offensive': 'Offensive',
                'secondary': 'Secondary',
                'aid': 'Aid',
            }
        factions = {entry.get('faction') for entry in entries}
        choices = []
        for faction in (*CAMPAIGN_FILTERS[1:], 'Neutral', 'Other'):
            if faction not in factions:
                continue
            label = 'Allied' if faction == 'Allies' else faction
            choices.append(('faction', faction, label))
        categories = {entry.get('category') for entry in entries}
        choices.extend(
            ('category', category, label)
            for category, label in category_labels.items()
            if category in categories
        )
        return choices

    def advanced_pool_entry_is_visible(self, entry, pool_key):
        """Match the campaign/Arsenal scope already used by Advanced cards."""
        if entry.get('shop_mission'):
            return True
        if entry.get('mission_category') == 'challenge':
            return self.selected_mission_category() == 'challenge' or self.optional_challenges_enabled()
        selected_campaign = self.campaign_var.get()
        arsenal_mode = self.reward_mode_var.get() == ARSENAL_MODE
        arsenal_factions = {
            faction for faction, variable in self.arsenal_faction_vars.items()
            if variable.get()
        }
        if arsenal_mode:
            return (
                entry.get('faction') == 'Neutral'
                or entry.get('faction') in arsenal_factions
            )
        return (
            selected_campaign == CAMPAIGN_FILTERS[0]
            or entry.get('faction') == 'Neutral'
            or entry.get('faction') == selected_campaign
        )

    def set_advanced_pool_only(self, pool_key, selector):
        """Include one faction/category; exclude other eligible pool entries."""
        if self.gameplay_settings_locked():
            return
        entries, target = self.advanced_pool_bulk_entries(pool_key)
        scope = [
            entry for entry in entries
            if self.advanced_pool_entry_is_visible(entry, pool_key)
            and self.advanced_pool_search_entry(pool_key, entry)
        ]
        if selector == 'special':
            included_ids = {entry['id'] for entry in scope if entry.get('special')}
        elif pool_key == 'missions':
            included_ids = {entry['id'] for entry in scope
                            if self.advanced_mission_matches_campaign(entry, selector)}
        else:
            included_ids = {entry['id'] for entry in scope if entry.get('faction') == selector}
        if not included_ids:
            return
        target.update(entry['id'] for entry in scope)
        target.difference_update(included_ids)
        self.save_current_launcher_config()
        self.update_mission_goal_limit()
        self.refresh_advanced_pool_views()

    def set_advanced_pool_group(self, pool_key, group_type, value, include):
        """Bulk-toggle one faction/category without changing other entries."""
        if self.gameplay_settings_locked():
            return
        entries, target = self.advanced_pool_bulk_entries(pool_key)
        scope = [
            entry for entry in entries
            if self.advanced_pool_entry_is_visible(entry, pool_key)
            and self.advanced_pool_search_entry(pool_key, entry)
        ]
        if group_type == 'special':
            matching_ids = {
                entry['id'] for entry in scope if entry.get('special')
            }
        elif group_type == 'campaign':
            matching_ids = {entry['id'] for entry in scope
                            if self.advanced_mission_matches_campaign(entry, value)}
        else:
            matching_ids = {
                entry['id']
                for entry in scope
                if entry.get(group_type) == value
            }
        if not matching_ids:
            return
        if include:
            target.difference_update(matching_ids)
            if pool_key == 'powers':
                self.enable_power_reward_categories(matching_ids)
        else:
            target.update(matching_ids)
        self.save_current_launcher_config()
        self.update_mission_goal_limit()
        self.refresh_advanced_pool_views()

    def set_advanced_pool_groups(
        self,
        pool_key,
        faction,
        category,
        include,
    ):
        """Bulk-toggle a faction/category intersection or the whole faction."""
        if self.gameplay_settings_locked():
            return
        entries, target = self.advanced_pool_bulk_entries(pool_key)
        matching_ids = {
            entry['id']
            for entry in entries
            if self.advanced_pool_entry_is_visible(entry, pool_key)
            and self.advanced_pool_search_entry(pool_key, entry)
            and (faction == 'all' or faction in (entry.get('factions') or (entry.get('faction'),)))
            and (
                category == 'all'
                or entry.get('category') == category
            )
        }
        if not matching_ids:
            return
        if include:
            target.difference_update(matching_ids)
            if pool_key == 'powers':
                self.enable_power_reward_categories(matching_ids)
        else:
            target.update(matching_ids)
        self.save_current_launcher_config()
        self.update_mission_goal_limit()
        self.refresh_advanced_pool_views()

    def on_campaign_filter_changed(self, _event=None):
        self.refresh_setting_states()
        self.update_mission_goal_limit()
        self.refresh_advanced_pool_views()

    def on_mission_pool_settings_changed(self):
        self.refresh_setting_states()
        self.update_mission_goal_limit()
        self.refresh_advanced_pool_views()
        if not self.state:
            self.redraw_mission_tree()

    def on_reward_mode_changed(self, _event=None):
        self.refresh_setting_states()

    def on_reward_weight_slider_changed(self, variable, value):
        weight = clamp_reward_weight(value, 0)
        if variable.get() != weight:
            variable.set(weight)

    def reset_reward_weights(self):
        if self.gameplay_settings_locked():
            return
        for definition in MAIN_REWARD_WEIGHT_TYPES:
            weight_id = definition['id']
            self.main_reward_weight_vars[weight_id].set(DEFAULT_REWARD_WEIGHT)
        for weight_id, _label in UNIT_BUFF_WEIGHT_TYPES:
            self.unit_buff_weight_vars[weight_id].set(DEFAULT_REWARD_WEIGHT)
        for weight_id, _label in POWER_BUFF_WEIGHT_TYPES:
            self.power_buff_weight_vars[weight_id].set(DEFAULT_REWARD_WEIGHT)
        self.save_current_launcher_config()

    def on_unlimited_hero_units_changed(self):
        if self.unlimited_hero_units_var.get():
            self.buff_type_vars['build_limit'].set(False)
        self.refresh_setting_states()

    def on_hero_limit_buff_changed(self):
        if self.buff_type_vars['build_limit'].get():
            self.unlimited_hero_units_var.set(False)
        self.refresh_setting_states()

    def on_unlimited_buildings_changed(self):
        if self.unlimited_buildings_var.get():
            self.buff_type_vars['building_limit'].set(False)
        self.refresh_setting_states()

    def on_building_limit_buff_changed(self):
        if self.buff_type_vars['building_limit'].get():
            self.unlimited_buildings_var.set(False)
        self.refresh_setting_states()

    def on_progression_mode_changed(self, _event=None):
        self.refresh_progression_setting_states()
        if not self.state:
            self.redraw_progression_views()

    def refresh_progression_setting_states(self):
        if not hasattr(self, 'grid_options_frame'):
            return
        if self.progression_mode_var.get() == 'Grid Mode':
            self.grid_options_frame.grid()
        else:
            self.grid_options_frame.grid_remove()

    def refresh_setting_states(self):
        if not hasattr(self, 'randomize_unit_access_check'):
            return
        chaos_mode = self.reward_mode_var.get() == 'Chaos'
        arsenal_mode = self.reward_mode_var.get() == ARSENAL_MODE
        buffs_enabled = bool(self.include_buff_rewards_var.get())
        unlimited_hero_units = bool(self.unlimited_hero_units_var.get())
        unlimited_buildings = bool(self.unlimited_buildings_var.get())
        special_buildings_enabled = bool(self.include_special_buildings_var.get())
        power_rewards_enabled = any((
            self.include_superweapon_rewards_var.get(),
            self.include_secondary_superweapon_rewards_var.get(),
            self.include_aid_power_rewards_var.get(),
        ))
        if chaos_mode or arsenal_mode:
            self.randomize_unit_access_var.set(True)
            self.randomize_unit_access_check.configure(state='disabled')
        else:
            self.randomize_unit_access_check.configure(state='normal')
        if chaos_mode or (
            not arsenal_mode and self.campaign_var.get() == 'All Campaigns'
        ):
            self.share_chaos_role_buffs_check.grid()
        else:
            self.share_chaos_role_buffs_check.grid_remove()
        self.share_chaos_role_buffs_check.configure(state='normal' if buffs_enabled else 'disabled')
        reward_source_enabled = bool(self.randomize_unit_access_var.get()) or buffs_enabled
        self.buff_allied_helpers_check.configure(
            state='normal' if reward_source_enabled else 'disabled'
        )
        for check in getattr(self, 'buff_type_checks', []):
            check.configure(state='normal' if buffs_enabled else 'disabled')
        build_limit_check = getattr(self, 'buff_type_checks_by_id', {}).get('build_limit')
        if build_limit_check is not None:
            build_limit_check.configure(
                state='normal' if buffs_enabled and not unlimited_hero_units else 'disabled'
            )
        building_limit_check = getattr(
            self, 'buff_type_checks_by_id', {}
        ).get('building_limit')
        if building_limit_check is not None:
            building_limit_check.configure(
                state=(
                    'normal'
                    if buffs_enabled and special_buildings_enabled
                    and not unlimited_buildings
                    else 'disabled'
                )
            )
        income_check = getattr(
            self, 'buff_type_checks_by_id', {}
        ).get('income')
        if income_check is not None:
            income_check.configure(
                state=(
                    'normal'
                    if buffs_enabled and special_buildings_enabled
                    else 'disabled'
                )
            )
        self.include_defensive_buildings_check.configure(
            state=(
                'normal' if reward_source_enabled and not arsenal_mode
                else 'disabled'
            )
        )
        self.include_special_buildings_check.configure(
            state=(
                'normal' if reward_source_enabled and not arsenal_mode
                else 'disabled'
            )
        )
        self.include_special_rewards_check.configure(
            state=(
                'normal'
                if reward_source_enabled or power_rewards_enabled
                else 'disabled'
            )
        )
        self.include_power_buff_rewards_check.configure(
            state='normal' if power_rewards_enabled else 'disabled'
        )
        starting_type_enabled = {
            'access': bool(self.randomize_unit_access_var.get()),
            'superweapon': bool(self.include_superweapon_rewards_var.get()),
            'secondary_superweapon': bool(
                self.include_secondary_superweapon_rewards_var.get()
            ),
            'aid_power': bool(self.include_aid_power_rewards_var.get()),
        }
        for reward_type, check in getattr(
            self, 'starting_reward_type_checks', {}
        ).items():
            check.configure(state=(
                'normal'
                if starting_type_enabled[reward_type] and not arsenal_mode
                else 'disabled'
            ))
        self.starting_reward_count_spinbox.configure(
            state='disabled' if arsenal_mode else 'normal'
        )
        self.starting_unlocks_settings_button.configure(
            state='disabled' if arsenal_mode else 'normal'
        )
        self.start_with_tier_one_units_check.configure(
            state='disabled' if arsenal_mode else 'normal'
        )
        self.start_with_tier_one_defenses_check.configure(
            state='disabled' if arsenal_mode else 'normal'
        )
        self.refresh_access_limit_controls()
        if arsenal_mode and self.progression_mode_var.get() != 'Shop Mode':
            self.arsenal_frame.grid()
        else:
            self.arsenal_frame.grid_remove()
        power_toggle_by_type = {
            'offensive': self.include_superweapon_rewards_var,
            'secondary': self.include_secondary_superweapon_rewards_var,
            'aid': self.include_aid_power_rewards_var,
        }
        for power_type, spinbox in self.arsenal_power_count_spinboxes.items():
            spinbox.configure(state=(
                'normal'
                if arsenal_mode and power_toggle_by_type[power_type].get()
                else 'disabled'
            ))
        for check in getattr(self, 'power_buff_type_checks', []):
            check.configure(
                state=(
                    'normal'
                    if power_rewards_enabled
                    and self.include_power_buff_rewards_var.get()
                    else 'disabled'
                )
            )
        for group, check in getattr(
            self, 'enemy_buff_group_controls', []
        ):
            check.configure(state='normal')
        for check, cap in getattr(
            self, 'advanced_enemy_buff_controls', []
        ):
            check.configure(state='normal')
            cap.configure(state='normal')
        self.refresh_enemy_reward_setting_help()
        self.prioritize_no_build_missions_check.configure(
            state=(
                'normal'
                if (
                    self.include_no_build_missions_var.get()
                    or self.include_no_build_production_missions_var.get()
                )
                else 'disabled'
            )
        )
        self.refresh_progression_setting_states()
        if (
            hasattr(self, 'workspace_tabs')
            and hasattr(self, 'advanced_tab')
            and self.workspace_tabs.select() == str(self.advanced_tab)
        ):
            self.refresh_advanced_pool_views()
        self._enforce_archipelago_control_lock()

    def refresh_access_limit_controls(self):
        """Clamp access-cap controls to the currently available reward pool."""
        if not hasattr(self, 'access_limits_frame'):
            return
        arsenal_mode = self.reward_mode_var.get() == ARSENAL_MODE
        if arsenal_mode:
            self.access_limits_frame.grid_remove()
            return
        self.access_limits_frame.grid()
        capacities = self.access_limit_capacities()
        enabled = bool(self.limit_access_rewards_var.get())
        show_options = enabled and any(capacities.values())
        if show_options:
            self.access_limit_options_frame.grid()
        else:
            self.access_limit_options_frame.grid_remove()
        self.limit_access_rewards_check.configure(
            state='normal' if any(capacities.values()) else 'disabled'
        )
        for category, variable, slider, label, row in (
            (
                'units', self.unit_access_limit_var,
                self.unit_access_limit_slider,
                self.unit_access_limit_max_label,
                self.unit_access_limit_row,
            ),
            (
                'powers', self.power_access_limit_var,
                self.power_access_limit_slider,
                self.power_access_limit_max_label,
                self.power_access_limit_row,
            ),
        ):
            maximum = capacities[category]
            if maximum > 0:
                row.grid()
            else:
                row.grid_remove()
            slider.set_bounds(1, max(1, maximum))
            try:
                value = int(variable.get())
            except (TypeError, ValueError, tk.TclError):
                value = 1
            bounded = max(1, min(max(1, maximum), value))
            if value != bounded:
                variable.set(bounded)
            slider.set(bounded)
            label.configure(text=f'1–{maximum} available')

    def update_mission_goal_limit(self):
        if not self.missions:
            return
        filtered_count = len(self.filtered_missions_for_seed())
        self.mission_goal_label.configure(text=f'Missions to finish (max {filtered_count})')
        self.campaign_label.configure(text=(
            f'Reward faction ({filtered_count} challenge maps)'
            if self.selected_mission_category() == 'challenge'
            else f'Co-op + challenges ({filtered_count})'
            if self.coop_mode_var.get() and self.optional_challenges_enabled()
            else f'Campaign + challenges ({filtered_count})'
            if self.optional_challenges_enabled()
            else f'Co-op maps ({filtered_count})' if self.coop_mode_var.get()
            else f'Campaign ({filtered_count})'
        ))
        self.mission_goal_spinbox.configure(to=max(1, filtered_count))
        if self.mission_goal_var.get() > filtered_count:
            self.mission_goal_var.set(max(1, filtered_count))
