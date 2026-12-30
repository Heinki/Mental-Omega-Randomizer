"""Window lifecycle, layout, busy state, search, and logging."""

from ._dependencies import (
    DARK_UI_PALETTE,
    GRID_LOCKED,
    LAUNCHER_LOG,
    LIGHT_UI_PALETTE,
    apply_launcher_color_mode,
    build_launcher_widgets,
    log_event,
    logging,
    messagebox,
    queue,
    save_config,
    sys,
    tk,
    threading,
    time,
    traceback,
)

from .game_mode_navigation import GameModeNavigationController


class WindowController(GameModeNavigationController):

    def close_launcher(self):
        """Keep cleanup polling alive until an active game safely exits."""
        process = getattr(self, 'active_game_process', None)
        if ((process is not None and process.poll() is None)
                or getattr(self, '_challenge_preparing', False)
                or getattr(self, '_coop_busy', False)):
            self._close_after_game = True
            self.withdraw()
            return
        self.disconnect_coop()
        self.shutdown_archipelago()
        self.cleanup_generated_root_maps()
        self.disable_generated_rules_for_client()
        self.destroy()

    def report_callback_exception(self, exc_type, exc_value, exc_traceback):
        detail = ''.join(traceback.format_exception(exc_type, exc_value, exc_traceback))
        log_event('ui_callback_failed', level=logging.ERROR, traceback=detail)
        if hasattr(self, 'log_text'):
            self.append_log(f'Unexpected launcher error: {exc_value}', error=True)
        messagebox.showerror(
            'Unexpected Error',
            f'The launcher encountered an error. Details were saved to:\n{LAUNCHER_LOG}',
        )

    def create_widgets(self):
        build_launcher_widgets(self)
        self.initialize_game_mode_navigation()
        self.refresh_coop_controls()

    def game_speed_controls_locked(self):
        process = getattr(self, 'active_game_process', None)
        return bool(
            (process is not None and process.poll() is None)
            or getattr(self, '_coop_busy', False)
            or getattr(self, '_challenge_preparing', False)
            or self.coop_guest_connected()
            or self.gameplay_settings_locked()
        )

    def refresh_game_speed_controls(self):
        """Keep shared launch callbacks compatible; MO has no speed selector."""

    def on_game_speed_changed(self, _event=None):
        if self.game_speed_controls_locked():
            self.game_speed_var.set(self.config.get('game_speed', '3 - Medium'))
            return
        self.config['game_speed'] = self.game_speed_var.get()
        save_config(self.config)
        self.publish_challenge_player_options()
        self.refresh_challenge_player_controls()

    def update_header_summary(self, *_args):
        """Show the core selected run settings beneath the launcher title."""
        seed = self.current_display_seed()
        parts = [
            self.campaign_var.get(),
            self.reward_mode_var.get(),
            self.progression_mode_var.get(),
            self.difficulty_var.get(),
        ]
        if self.selected_mission_category() == 'challenge':
            parts.append(f'Challenges · {self.selected_challenge_player_count()} human(s)')
        elif self.coop_mode_var.get():
            parts.append('Co-op')
        if seed:
            parts.insert(0, f'Seed: {seed}')
        if self.archipelago_run_active():
            parts.append('Archipelago')
        elif self.archipelago_run_staged():
            parts.append('Standalone — AP YAML ready')
        self.header_summary_var.set(' • '.join(parts))
        if hasattr(self, 'copy_seed_button'):
            self.copy_seed_button.configure(
                state='normal' if seed else 'disabled'
            )
        self.sync_debug_completion_controls()

    def current_display_seed(self):
        """Return the seed belonging to the currently displayed run."""
        shop_run = getattr(self, 'shop_run', None)
        if self.progression_mode_var.get() == 'Shop Mode':
            return str(getattr(shop_run, 'seed', '') or '')
        return str(self.active_launch_seed() or '')

    def copy_active_seed(self):
        seed = self.current_display_seed()
        if not seed:
            return
        self.clipboard_clear()
        self.clipboard_append(seed)
        self.update()
        if hasattr(self, 'append_log'):
            self.append_log(f'Copied seed {seed} to the clipboard.')

    def sync_debug_completion_controls(self):
        """Keep the Shop override hidden inside the expanded launcher log."""
        shop_selected = self.progression_mode_var.get() == 'Shop Mode'
        if hasattr(self, 'debug_complete_button'):
            if shop_selected:
                self.debug_complete_button.grid_remove()
            else:
                self.debug_complete_button.grid()
            self.debug_complete_button.configure(
                state='disabled' if self.coop_guest_connected() else 'normal'
            )
        if hasattr(self, 'compact_complete_button'):
            self.compact_complete_button.configure(
                state='disabled' if self.coop_guest_connected() else 'normal'
            )
        if not hasattr(self, 'shop_debug_complete_button'):
            return
        if shop_selected and self.log_visible_var.get():
            self.refresh_shop_debug_completion_choices()
            self.shop_debug_mission_combo.grid()
            self.shop_debug_complete_button.grid()
            self.shop_debug_complete_button.configure(
                state='disabled' if self.coop_guest_connected() else 'normal'
            )
        else:
            self.shop_debug_mission_combo.grid_remove()
            self.shop_debug_complete_button.grid_remove()

    def toggle_settings_panel(self):
        self.unlock_hover_card_key = None
        self.set_unlock_grid_highlights(())
        if getattr(self, '_compact_window_layout', False):
            self._compact_details_visible = not getattr(self, '_compact_details_visible', False)
        else:
            self.settings_panel_visible = not self.settings_panel_visible
        self.sync_workspace_layout()
        self.on_info_tab_changed()
        self.after_idle(self.resize_grid_canvas_window)

    def on_main_frame_configure(self, event):
        """Keep the active workspace usable at laptop sizes and display scales."""
        self.sync_workspace_layout(event.width)
        scale = self.winfo_fpixels('1i') / 96
        short = event.height < 560 * scale or event.width < 700 * scale
        cramped = event.height < 440 * scale
        self.subtitle_label.grid_remove() if cramped else self.subtitle_label.grid()
        self.header_label.configure(
            text=self._compact_window_heading if short else self._full_window_heading,
            font=('Segoe UI', 10 if short else 14, 'bold'),
        )
        action_width = self.settings_toggle_button.master.winfo_reqwidth()
        text_width = max(160, event.width - action_width - 36)
        for label in (self.header_label, self.subtitle_label):
            label.configure(wraplength=0 if short else text_width, width=1 if short else 0)
        if hasattr(self, 'status_label'):
            self.status_label.configure(
                wraplength=0 if short else max(160, event.width - 24),
                width=1 if short else 0,
            )
        text_height = int(self.tk.call('font', 'metrics', 'TkDefaultFont', '-linespace'))
        for style, minimum in (('Treeview', 22), ('ShopCameo.Treeview', 52),
                               ('StartingUnlocks.Treeview', 52)):
            self.style.configure(style, rowheight=max(minimum, text_height + 6))

    def populate_workspace_menu(self):
        """Keep every notebook page reachable when its tab strip overflows."""
        menu = self.workspace_menu
        for submenu in menu.winfo_children():
            submenu.destroy()
        menu.delete(0, 'end')

        def open_page(path):
            for notebook, page in path:
                notebook.select(page)
            self._compact_details_visible = False
            self.sync_workspace_layout()

        def notebooks_in(widget):
            for child in widget.winfo_children():
                if child.winfo_class() == 'TNotebook':
                    yield child
                else:
                    yield from notebooks_in(child)

        def populate(target, notebook, path=()):
            for page in notebook.tabs():
                state = str(notebook.tab(page, 'state'))
                if state == 'hidden':
                    continue
                label = notebook.tab(page, 'text')
                page_path = (*path, (notebook, page))
                children = tuple(notebooks_in(self.nametowidget(page)))
                if children:
                    submenu = tk.Menu(target, tearoff=False)
                    target.add_cascade(label=label, menu=submenu, state=state)
                    submenu.add_command(label=f'Open {label}',
                                        command=lambda value=page_path: open_page(value))
                    submenu.add_separator()
                    for child in children:
                        populate(submenu, child, page_path)
                else:
                    target.add_command(label=label, state=state,
                                       command=lambda value=page_path: open_page(value))

        populate(menu, self.workspace_tabs)

    def sync_workspace_layout(self, width=None):
        """Use one full-width pane on small screens, with an explicit way back."""
        if not all(hasattr(self, name) for name in (
            'workspace_tabs', 'right_frame', 'compact_action_row', 'style',
        )):
            return
        width = width if width is not None else self.main_frame.winfo_width()
        if width <= 1:
            width = self.winfo_width() - 24
        scale = self.winfo_fpixels('1i') / 96
        cramped = self.main_frame.winfo_height() < 440 * scale
        compact = width < round(1200 * scale) or cramped
        tight = width < 700 * scale or self.main_frame.winfo_height() < 560 * scale
        full_workspace = (self.final_fortress_mode_selected()
                          or self.progression_mode_var.get() == 'Shop Mode')
        details = (getattr(self, '_compact_details_visible', False)
                   if compact else self.settings_panel_visible)
        signature = (compact, full_workspace, details, tight, cramped, round(scale, 3))
        if signature == getattr(self, '_workspace_layout_signature', None):
            return
        self._workspace_layout_signature = signature
        self._compact_window_layout = compact
        self.workspace_tabs.configure(style=(
            'Compact.Randomizer.TNotebook' if cramped else 'Randomizer.TNotebook'))
        self.workspace_menu_button.grid() if compact else self.workspace_menu_button.grid_remove()
        self.style.configure('Randomizer.TNotebook.Tab',
                             padding=(8, 5) if compact else (16, 7))
        split = not compact and not full_workspace and details
        self.main_frame.columnconfigure(0, weight=13 if split else 1,
                                        uniform='content' if split else '')
        self.main_frame.columnconfigure(1, weight=6 if split else 0,
                                        minsize=round(396 * scale) if split else 0,
                                        uniform='content' if split else '')
        self.workspace_tabs.grid()
        self.workspace_tabs.grid_configure(columnspan=1 if split else 2,
                                            padx=(0, 12) if split else 0)
        self.compact_action_row.grid_remove()
        self.right_frame.grid_remove()
        if full_workspace:
            self.settings_toggle_button.grid_remove()
        else:
            self.settings_toggle_button.grid()
            if details:
                self.right_frame.grid(row=2, column=1 if split else 0,
                                      columnspan=1 if split else 2)
                if compact:
                    self.workspace_tabs.grid_remove()
                self.settings_toggle_button.configure(
                    text=('Back' if tight else 'Back to Workspace') if compact else 'Hide Details')
            else:
                self.compact_action_row.grid()
                self.settings_toggle_button.configure(text='Details' if tight else 'Show Details')
        self.after_idle(self.resize_grid_canvas_window)

    def on_workspace_tab_changed(self, _event=None):
        """Refresh content whose layout depends on wide workspace dimensions."""
        if not hasattr(self, 'workspace_tabs'):
            return
        selected = self.workspace_tabs.select()
        shop_tab_selected = (
            hasattr(self, 'shop_tab') and selected == str(self.shop_tab)
        )
        shop_mode_selected = (
            hasattr(self, 'progression_mode_var')
            and self.progression_mode_var.get() == 'Shop Mode'
        )
        self.sync_workspace_layout()
        if hasattr(self, 'settings_tab') and selected == str(self.settings_tab):
            if shop_mode_selected:
                self.after_idle(self.refresh_visible_shop_setup)
            self.after_idle(
                lambda: self.layout_settings_sections(
                    self.settings_canvas.winfo_width()
                )
            )
        elif hasattr(self, 'advanced_tab') and selected == str(self.advanced_tab):
            self.on_advanced_notebook_tab_changed()
        elif shop_tab_selected:
            self.after_idle(self.refresh_shop_tab_if_changed)
        elif (
            hasattr(self, 'mission_view_frame')
            and selected == str(self.mission_view_frame)
        ):
            self.after_idle(self.resize_grid_canvas_window)

    def on_info_tab_changed(self, _event=None):
        if self.details_view_visible():
            if getattr(self, '_details_view_dirty', False):
                self.after_idle(
                    lambda: self.refresh_progress_view(refresh_unlocks=False)
                )
            return
        if (
            getattr(self, '_enemy_buffs_view_dirty', False)
            and hasattr(self, 'info_tabs')
            and hasattr(self, 'enemy_buffs_tab')
            and self.info_tabs.select() == str(self.enemy_buffs_tab)
        ):
            self.after_idle(self.refresh_enemy_buffs_view)
            return
        if not self.unlocks_view_visible():
            return
        if self.unlock_summary_visible():
            if getattr(self, '_unlocks_view_dirty', False):
                self.after_idle(self.refresh_unlocks_view)
        else:
            self.after_idle(self.refresh_unlock_dashboard)

    def ui_palette(self):
        return DARK_UI_PALETTE if self.dark_mode_var.get() else LIGHT_UI_PALETTE

    def ensure_checkbutton_indicator(self):
        """Use a real tick instead of Clam's X-shaped checkbox marker."""
        style = self.style

        def checkbox_image(fill, border, tick=None):
            photo = tk.PhotoImage(master=self, width=16, height=16)
            photo.put(border, to=(0, 0, 16, 16))
            photo.put(fill, to=(2, 2, 14, 14))
            if tick:
                # Thick, compact check mark that remains clear at 100% scaling.
                for x, y in (
                    (3, 8), (4, 9), (5, 10), (6, 11),
                    (7, 10), (8, 9), (9, 8), (10, 7),
                    (11, 6), (12, 5),
                ):
                    photo.put(tick, to=(x, y, min(16, x + 2), min(16, y + 2)))
            return photo

        if not hasattr(self, 'checkbox_indicator_images'):
            self.checkbox_indicator_images = {
                'light_off': checkbox_image('#eef0f2', '#68717a'),
                'light_on': checkbox_image('#68717a', '#4f565d', '#ffffff'),
                'dark_off': checkbox_image('#353b43', '#8d97a3'),
                'dark_on': checkbox_image('#626b76', '#a5afb9', '#ffffff'),
            }

        mode = 'dark' if self.dark_mode_var.get() else 'light'
        element = f'Randomizer.{mode}.Checkbutton.indicator'
        if element not in style.element_names():
            images = self.checkbox_indicator_images
            style.element_create(
                element,
                'image',
                images[f'{mode}_off'],
                ('disabled', 'selected', images[f'{mode}_on']),
                ('disabled', images[f'{mode}_off']),
                ('selected', images[f'{mode}_on']),
                sticky='',
            )
        style.layout(
            'TCheckbutton',
            [
                ('Checkbutton.padding', {
                    'sticky': 'nswe',
                    'children': [
                        (element, {'side': 'left', 'sticky': ''}),
                        ('Checkbutton.focus', {
                            'side': 'left',
                            'sticky': 'w',
                            'children': [
                                ('Checkbutton.label', {'sticky': 'nswe'}),
                            ],
                        }),
                    ],
                }),
            ],
        )

    def apply_color_mode(self):
        apply_launcher_color_mode(self)

    def save_ui_preferences(self):
        self.config['dark_mode'] = bool(self.dark_mode_var.get())
        self.config['hide_reward_details'] = bool(self.hide_reward_details_var.get())
        self.config['hide_locked_grid_missions'] = bool(
            self.hide_locked_grid_missions_var.get()
        )
        save_config(self.config)

    def on_dark_mode_changed(self):
        self.apply_color_mode()
        self.save_ui_preferences()
        if hasattr(self, 'grid_content_frame'):
            self.grid_render_signature = None
            self.redraw_grid()
        self.unlock_dashboard_signature = None
        self.refresh_progress_view()
        if hasattr(self, 'archipelago_history_text'):
            self.configure_archipelago_message_tags()

    def on_hide_reward_details_changed(self):
        self.save_ui_preferences()
        self.refresh_progress_view()

    def on_hide_locked_grid_missions_changed(self):
        self.save_ui_preferences()
        self.refresh_grid_mission_visibility()
        self.refresh_progress_view()

    def refresh_grid_mission_visibility(self):
        if (
            self.grid_mission_names_hidden()
            and self.active_progression_mode() == 'Grid Mode'
            and self.state
        ):
            states = self.sync_grid_progression()
            selected_code = self.selected_mission_code()
            if states.get(selected_code) == GRID_LOCKED:
                visible_code = next(
                    (code for code, state in states.items() if state != GRID_LOCKED),
                    None,
                )
                if visible_code:
                    visible_index = next(
                        (
                            index
                            for index, mission in enumerate(self.missions)
                            if mission.get('code') == visible_code
                        ),
                        None,
                    )
                    if visible_index is not None:
                        self.selected_index.set(visible_index)
        self.refresh_grid_tiles()

    def show_busy(self, title, detail='Please wait.'):
        first_busy = self.busy_depth == 0
        self.busy_depth += 1
        self.busy_title.configure(text=title)
        self.busy_detail_text = detail
        if first_busy:
            self.busy_started_at = time.monotonic()
            self.update_busy_elapsed()
        self.busy_overlay.place(x=0, y=0, relwidth=1, relheight=1)
        self.busy_overlay.lift()
        self.busy_progress.stop()
        self.busy_progress.configure(
            mode='indeterminate', maximum=100, value=0
        )
        if first_busy:
            self.animate_busy()
        # Tk cursor names differ by windowing system: Windows provides
        # ``wait`` while X11 commonly provides ``watch``. Prefer the native
        # Windows cursor and fall back without making startup depend on either.
        for cursor_name in ('wait', 'watch'):
            try:
                self.configure(cursor=cursor_name)
                break
            except tk.TclError:
                continue
        try:
            self.busy_overlay.grab_set()
        except tk.TclError:
            pass

    def animate_busy(self):
        """Advance the progress bar while Tk processes ordinary UI events."""
        self._busy_animation_after_id = None
        if not self.busy_depth:
            return
        if str(self.busy_progress['mode']) == 'indeterminate':
            self.busy_progress.step(2)
        self._busy_animation_after_id = self.after(60, self.animate_busy)

    def update_busy_elapsed(self):
        if not self.busy_depth:
            return
        elapsed = max(0, int(time.monotonic() - self.busy_started_at))
        self.busy_detail.configure(
            text=f'{self.busy_detail_text}\nElapsed: {elapsed}s',
        )
        self.busy_update_after_id = self.after(1000, self.update_busy_elapsed)

    def hide_busy(self):
        self.busy_depth = max(0, self.busy_depth - 1)
        if self.busy_depth:
            return
        busy_after_id = self.__dict__.pop('busy_update_after_id', None)
        if busy_after_id is not None:
            try:
                self.after_cancel(busy_after_id)
            except tk.TclError:
                pass
        animation_after_id = self.__dict__.pop('_busy_animation_after_id', None)
        if animation_after_id is not None:
            try:
                self.after_cancel(animation_after_id)
            except tk.TclError:
                pass
        self.busy_progress.stop()
        try:
            if self.grab_current() == self.busy_overlay:
                self.busy_overlay.grab_release()
        except tk.TclError:
            pass
        self.busy_overlay.place_forget()
        self.configure(cursor='')
        self.refresh_game_mode_navigation()

    def queue_busy_progress(self, detail, current=None, total=None):
        """Queue a real worker stage without reading Tk from that worker."""
        self.ui_queue.put(('progress', (detail, current, total)))

    def update_busy_progress(self, detail, current=None, total=None):
        if not self.busy_depth:
            return
        self.busy_detail_text = detail
        if total is not None and current is not None and total > 0:
            self.busy_progress.stop()
            self.busy_progress.configure(
                mode='determinate',
                maximum=total,
                value=max(0, min(current, total)),
            )
        else:
            self.busy_progress.configure(mode='indeterminate')
        elapsed = max(0, int(time.monotonic() - self.busy_started_at))
        self.busy_detail.configure(
            text=f'{self.busy_detail_text}\nElapsed: {elapsed}s',
        )

    def run_in_background(self, title, detail, callback, on_success, on_error,
                          *, busy_if_pending=None):
        """Run filesystem/CPU work without blocking Tk's event loop."""
        # Cached artwork can finish before Tk even polls the result queue.
        # Start it immediately and let only outstanding, visible work grab Tk.
        shown = busy_if_pending is None
        if shown:
            self.show_busy(title, detail)
        else:
            finished = threading.Event()

            def show_if_needed():
                nonlocal shown
                if not finished.is_set() and not self.busy_depth and busy_if_pending():
                    self.show_busy(title, detail)
                    shown = True

            self.after(120, show_if_needed)

        def worker():
            previous_switch_interval = sys.getswitchinterval()
            # Reward planning is Python-heavy. A shorter handoff interval keeps
            # Tk's elapsed label and indeterminate bar repainting smoothly.
            if busy_if_pending is None:
                sys.setswitchinterval(min(previous_switch_interval, 0.0005))
            try:
                result = callback()
            except Exception as exc:
                error_detail = traceback.format_exc()

                def deliver_error(exc=exc, error_detail=error_detail):
                    if shown:
                        self.hide_busy()
                    try:
                        on_error(exc, error_detail)
                    except Exception:
                        self.append_log(traceback.format_exc(), error=True)

                self.ui_queue.put(('callback', deliver_error))
                return
            finally:
                if busy_if_pending is not None:
                    finished.set()
                else:
                    sys.setswitchinterval(previous_switch_interval)

            def deliver_result(result=result):
                # Keep the modal visible until the result has been displayed.
                try:
                    on_success(result)
                except Exception as exc:
                    if shown:
                        self.hide_busy()
                    on_error(exc, traceback.format_exc())
                else:
                    if shown:
                        self.hide_busy()

            self.ui_queue.put(('callback', deliver_result))

        self.after(
            50 if shown else 0,
            lambda: threading.Thread(
                target=worker,
                name='MentalOmegaRandomizerWorker',
                daemon=True,
            ).start(),
        )

    def process_ui_queue(self):
        pending = False
        try:
            try:
                deadline = time.perf_counter() + 0.012
                processed = 0
                while processed < 100 and time.perf_counter() < deadline:
                    kind, payload = self.ui_queue.get_nowait()
                    processed += 1
                    if kind == 'log':
                        message, error = payload
                        self.append_log_to_widgets(message, error=error)
                    elif kind == 'callback':
                        payload()
                    elif kind == 'progress':
                        self.update_busy_progress(*payload)
                    elif kind == 'archipelago':
                        self.handle_archipelago_event(payload)
                pending = not self.ui_queue.empty()
            except queue.Empty:
                pass
        finally:
            self.after(1 if pending else 40, self.process_ui_queue)

    def on_settings_content_configure(self, _event=None):
        if hasattr(self, 'settings_viewport'):
            self.settings_viewport._schedule_resize()

    def layout_settings_sections(self, width):
        """Use two Settings columns when workspace width can support them."""
        normal_names = (
            'settings_intro_label',
            'seed_settings_frame',
            'mission_appearance_column',
            'mission_pool_frame',
            'reward_frame',
            'arsenal_frame',
            'buff_frame',
            'power_buff_frame',
            'weight_settings_frame',
            'assistance_frame',
            'appearance_frame',
        )
        required = (*normal_names, 'shop_settings_frame')
        if not all(hasattr(self, name) for name in required):
            return
        fortress_mode = self.final_fortress_mode_selected()
        shop_mode = not fortress_mode and self.progression_mode_var.get() == 'Shop Mode'
        self.coop_controls_frame.grid_remove() if shop_mode else self.coop_controls_frame.grid()
        self.shop_coop_row.grid() if shop_mode else self.shop_coop_row.grid_remove()
        left_width = max(self.seed_settings_frame.winfo_reqwidth(),
                         self.mission_pool_frame.winfo_reqwidth(),
                         self.reward_frame.winfo_reqwidth())
        right_width = max(self.mission_appearance_column.winfo_reqwidth(),
                          self.assistance_frame.winfo_reqwidth(),
                          self.appearance_frame.winfo_reqwidth())
        wide = int(width or 0) >= max(840, left_width + right_width + 32)
        buff_columns = 1 if int(width or 0) < 600 else 2
        layout_signature = (fortress_mode, shop_mode, wide, buff_columns)
        if self.__dict__.get('_settings_layout_signature') == layout_signature:
            return
        self._settings_layout_signature = layout_signature
        widgets = [getattr(self, name) for name in required]
        for widget in widgets:
            widget.grid_forget()

        normal_intro = self.__dict__.setdefault(
            '_campaign_settings_intro_text', self.settings_intro_label.cget('text'))
        self.settings_intro_label.configure(text=(
            'Configure Final Fortress co-op and launcher appearance. '
            'Defense setup and permanent perks are in the Final Fortress tab.'
            if fortress_mode else normal_intro))
        self.appearance_frame.configure(
            text='Appearance' if fortress_mode else 'Appearance & Hidden Settings')
        for widget in (self.map_colors_frame, self.hide_reward_details_check,
                       self.hide_locked_grid_missions_check):
            widget.grid_remove() if fortress_mode else widget.grid()

        if fortress_mode:
            self.settings_frame.columnconfigure(0, weight=1, uniform='')
            self.settings_frame.columnconfigure(1, weight=1 if wide else 0, uniform='')
            self.settings_intro_label.grid(
                row=0, column=0, columnspan=2 if wide else 1,
                sticky='ew', pady=(0, 8))
            self.mission_appearance_column.grid(
                row=1, column=0, sticky='new', padx=(0, 4) if wide else 0)
            self.appearance_frame.grid(
                row=1 if wide else 2, column=1 if wide else 0,
                sticky='new', padx=(4, 0) if wide else 0, pady=(8, 0))
            self.on_settings_content_configure()
            return

        if shop_mode:
            self.settings_frame.columnconfigure(0, weight=1, uniform='')
            self.settings_frame.columnconfigure(1, weight=0, uniform='')
            self.shop_settings_frame.grid(
                row=0, column=0, sticky='new'
            )
            self.on_settings_content_configure()
            return

        self.settings_frame.columnconfigure(
            0, weight=7 if wide else 1, uniform=''
        )
        self.settings_frame.columnconfigure(
            1, weight=5 if wide else 0, uniform=''
        )
        self.settings_intro_label.grid(
            row=0,
            column=0,
            columnspan=2 if wide else 1,
            sticky='ew',
            pady=(0, 8),
        )
        if wide:
            self.seed_settings_frame.grid(
                row=1, column=0, sticky='nsew', padx=(0, 4)
            )
            self.mission_appearance_column.grid(
                row=1, column=1, sticky='new', padx=(4, 0)
            )
            self.mission_pool_frame.grid(
                row=2, column=0, sticky='nsew', padx=(0, 4), pady=(8, 0)
            )
            self.assistance_frame.grid(
                row=2, column=1, sticky='nsew', padx=(4, 0), pady=(8, 0)
            )
            self.reward_frame.grid(
                row=3, column=0, sticky='nsew', padx=(0, 4), pady=(8, 0)
            )
            self.appearance_frame.grid(
                row=3, column=1, sticky='new', padx=(4, 0), pady=(8, 0)
            )
            self.buff_frame.grid(
                row=4,
                column=0,
                columnspan=2,
                sticky='nsew',
                pady=(8, 0),
            )
            self.arsenal_frame.grid(
                row=5,
                column=0,
                columnspan=2,
                sticky='nsew',
                pady=(8, 0),
            )
            self.power_buff_frame.grid(
                row=6,
                column=0,
                columnspan=2,
                sticky='nsew',
                pady=(8, 0),
            )
            self.weight_settings_frame.grid(
                row=7,
                column=0,
                columnspan=2,
                sticky='nsew',
                pady=(8, 0),
            )
        else:
            normal_widgets = [getattr(self, name) for name in normal_names]
            for row, widget in enumerate(normal_widgets[1:], start=1):
                widget.grid(row=row, column=0, sticky='ew', pady=(8, 0))
        if self.reward_mode_var.get() != 'Randomizer Arsenal':
            self.arsenal_frame.grid_remove()
        for frame, checks in (
            (self.buff_frame, self.buff_type_checks),
            (self.power_buff_frame, self.power_buff_type_checks),
        ):
            frame.columnconfigure(0, weight=1)
            frame.columnconfigure(1, weight=1 if buff_columns == 2 else 0)
            for index, check in enumerate(checks):
                check.grid_configure(
                    row=index // buff_columns,
                    column=index % buff_columns,
                )
        self.on_settings_content_configure()

    def on_settings_canvas_configure(self, event):
        self.layout_settings_sections(event.width)
        if hasattr(self, 'settings_intro_label'):
            self.settings_intro_label.configure(wraplength=max(220, event.width - 32))
        if hasattr(self, 'rewards_per_check_message_label'):
            self.rewards_per_check_message_label.configure(
                wraplength=max(
                    180,
                    (event.width // 2 if event.width >= 720 else event.width) - 64,
                )
            )
        if hasattr(self, 'assistance_description_label'):
            self.assistance_description_label.configure(
                wraplength=max(
                    220,
                    (event.width // 2 if event.width >= 720 else event.width) - 64,
                )
            )
        self.on_settings_content_configure()

    def on_settings_control_mousewheel(self, event):
        """Scroll Settings without changing the focused readonly control."""
        if hasattr(self, 'settings_canvas'):
            self.settings_canvas.yview_scroll(-1 if event.delta > 0 else 1, 'units')
        return 'break'

    def layout_shop_content(self, width):
        """Stack mission cards and wrap their text when workspace is narrow."""
        if not hasattr(self, 'shop_mission_cards'):
            return
        logical_width = width / (self.winfo_fpixels('1i') / 96)
        compact = logical_width < 900
        columns = 1 if compact else 3
        for column in range(3):
            self.shop_choices_frame.columnconfigure(
                column,
                weight=1 if column < columns else 0,
                uniform='shop_missions' if not compact else '',
            )
        for index, card in enumerate(self.shop_mission_cards):
            row = index if compact else 0
            column = 0 if compact else index
            card['frame'].grid_configure(
                row=row,
                column=column,
                padx=(0 if column == 0 else 4, 0),
                pady=(0 if row == 0 else 4, 0),
            )

        header_columns = 2 if logical_width < 520 else 3 if compact else 6
        for column in range(6):
            self.shop_header_frame.columnconfigure(
                column, weight=1 if column < header_columns else 0
            )
        for index, label in enumerate(self.shop_header_labels):
            label.configure(wraplength=max(120, width // header_columns - 24))
            label.grid_configure(
                row=index // header_columns,
                column=index % header_columns,
                pady=(3 if compact and index >= header_columns else 0, 0),
            )

    def on_grid_configure(self, _event=None):
        """Keep cached Grid content and canvas viewport dimensions aligned."""
        self.schedule_grid_canvas_resize()

    def schedule_grid_canvas_resize(self):
        if getattr(self, '_grid_canvas_resize_pending', False):
            return
        self._grid_canvas_resize_pending = True
        self.after_idle(self.resize_grid_canvas_window)

    def resize_grid_canvas_window(self):
        self._grid_canvas_resize_pending = False
        if not hasattr(self, 'grid_canvas_window'):
            return
        width = max(
            self.grid_canvas.winfo_width(),
            self.grid_content_frame.winfo_reqwidth(),
        )
        height = max(
            self.grid_canvas.winfo_height(),
            self.grid_content_frame.winfo_reqheight(),
        )
        size = (width, height)
        if size != getattr(self, '_grid_canvas_content_size', None):
            self._grid_canvas_content_size = size
            self.grid_canvas.itemconfigure(
                self.grid_canvas_window,
                width=width,
                height=height,
            )
            self.grid_canvas.configure(scrollregion=(0, 0, width, height))

    def grid_canvas_contains_pointer(self):
        if (
            not hasattr(self, 'grid_canvas')
            or self.active_progression_mode() != 'Grid Mode'
            or not self.grid_frame.winfo_ismapped()
        ):
            return False
        pointer_x = self.winfo_pointerx()
        pointer_y = self.winfo_pointery()
        left = self.grid_canvas.winfo_rootx()
        top = self.grid_canvas.winfo_rooty()
        return (
            left <= pointer_x <= left + self.grid_canvas.winfo_width()
            and top <= pointer_y <= top + self.grid_canvas.winfo_height()
        )

    def on_grid_mousewheel(self, event):
        if not self.grid_canvas_contains_pointer():
            return None
        self.grid_canvas.yview_scroll(-1 if event.delta > 0 else 1, 'units')
        return 'break'

    def on_grid_shift_mousewheel(self, event):
        if not self.grid_canvas_contains_pointer():
            return None
        self.grid_canvas.xview_scroll(-1 if event.delta > 0 else 1, 'units')
        return 'break'

    @staticmethod
    def on_unlock_mousewheel(event, canvas):
        up = getattr(event, 'delta', 0) > 0 or getattr(event, 'num', 0) == 4
        canvas.yview_scroll(-1 if up else 1, 'units')
        return 'break'

    def on_unlock_canvas_configure(self, faction, canvas, window, width):
        canvas.itemconfigure(window, width=max(1, width))
        self.after_idle(
            lambda selected=faction: self.layout_unlock_dashboard_faction(selected)
        )

    def layout_unlock_dashboard_faction(self, faction):
        sections = getattr(self, 'unlock_dashboard_sections', {}).get(faction)
        canvas = getattr(self, 'unlock_icon_canvases', {}).get(faction)
        if not sections or canvas is None:
            return
        columns = max(2, min(4, max(1, canvas.winfo_width() - 8) // 84))
        column_cache = getattr(self, 'unlock_dashboard_columns', {})
        if column_cache.get(faction) == columns:
            return
        column_cache[faction] = columns
        self.unlock_dashboard_columns = column_cache
        row = 0
        for heading, cards in sections:
            heading.grid_configure(row=row, column=0, columnspan=columns)
            row += 1
            for index, card in enumerate(cards):
                card.grid_configure(
                    row=row + index // columns,
                    column=index % columns,
                )
            row += (len(cards) + columns - 1) // columns

    def set_unlock_grid_highlights(self, mission_codes):
        previous = set(getattr(self, 'unlock_hover_grid_codes', set()))
        current = set(mission_codes or ())
        if previous == current:
            return
        self.unlock_hover_grid_codes = current
        if self.active_progression_mode() == 'Grid Mode':
            self.refresh_grid_tiles(previous | current)
        else:
            self.refresh_mission_tree_unlock_highlights(previous | current)

    def refresh_mission_tree_unlock_highlights(self, mission_codes=None):
        current = set(getattr(self, 'unlock_hover_grid_codes', set()))
        codes = set(mission_codes or current)
        for item in self.missions_tree.get_children():
            try:
                code = self.missions[int(item)]['code']
            except (IndexError, TypeError, ValueError):
                continue
            if mission_codes is not None and code not in codes:
                continue
            tags = [tag for tag in self.missions_tree.item(item, 'tags')
                    if tag != 'unlock_available']
            if code in current:
                tags.append('unlock_available')
            self.missions_tree.item(item, tags=tuple(tags))

    def on_unlock_card_enter(self, card, entry=None):
        entry = entry or getattr(card, 'unlock_entry', {})
        self.unlock_hover_card_key = entry.get('key')
        mission_codes = (
            entry['sources'].get('available_codes', ())
            if entry.get('status') == 'available' and not entry.get('privacy')
            else ()
        )
        self.set_unlock_grid_highlights(mission_codes)

    def on_unlock_card_leave(self, card=None):
        # Tk can briefly report Leave while creating a tooltip Toplevel. Wait
        # one event turn and clear only when the pointer truly left the card.
        def clear_if_outside():
            entry = getattr(card, 'unlock_entry', {}) if card is not None else {}
            card_key = entry.get('key')
            if card_key != getattr(self, 'unlock_hover_card_key', None):
                return
            current_card = getattr(self, 'unlock_dashboard_cards', {}).get(
                card_key, {}
            ).get('card')
            # A cameo refresh may replace the widget beneath a stationary
            # pointer. The replacement still represents the hovered reward.
            if current_card is not None and current_card is not card:
                return
            if card is not None and card.winfo_exists():
                x, y = self.winfo_pointerx(), self.winfo_pointery()
                left, top = card.winfo_rootx(), card.winfo_rooty()
                if left <= x < left + card.winfo_width() and top <= y < top + card.winfo_height():
                    return
            self.unlock_hover_card_key = None
            self.set_unlock_grid_highlights(())

        self.after(20, clear_if_outside)

    def focus_unlock_search(self, _event=None):
        if hasattr(self, 'info_tabs') and hasattr(self, 'unlocks_tab'):
            self.info_tabs.select(self.unlocks_tab)
        if hasattr(self, 'unlocks_notebook'):
            tabs = self.unlocks_notebook.tabs()
            if tabs:
                self.unlocks_notebook.select(tabs[-1])
        if hasattr(self, 'unlock_search_entry'):
            self.unlock_search_entry.focus_set()
            self.unlock_search_entry.select_range(0, 'end')
        self.refresh_unlock_search()
        return 'break'

    def clear_unlock_search(self, _event=None):
        self.unlock_search_var.set('')
        if hasattr(self, 'unlock_search_entry'):
            self.unlock_search_entry.focus_set()
        return 'break'

    def refresh_unlock_search(self, *_args):
        if not hasattr(self, 'unlocks_text'):
            return

        term = self.unlock_search_var.get().strip()
        self.unlocks_text.tag_remove('search_match', '1.0', 'end')
        self.unlocks_text.tag_remove('search_current', '1.0', 'end')
        self.unlock_search_current = None
        if not term:
            if hasattr(self, 'unlock_search_status'):
                self.unlock_search_status.config(text='')
            return

        count = tk.IntVar(value=0)
        start = '1.0'
        first_match = None
        matches = 0
        while True:
            pos = self.unlocks_text.search(term, start, stopindex='end', nocase=True, count=count)
            if not pos or count.get() <= 0:
                break
            end = f'{pos}+{count.get()}c'
            if first_match is None:
                first_match = pos
            self.unlocks_text.tag_add('search_match', pos, end)
            matches += 1
            start = end

        if hasattr(self, 'unlock_search_status'):
            self.unlock_search_status.config(text=f'{matches} found' if matches else 'No match')
        if first_match:
            self.set_unlock_search_current(first_match, len(term))

    def set_unlock_search_current(self, pos, length):
        self.unlocks_text.tag_remove('search_current', '1.0', 'end')
        self.unlock_search_current = pos
        self.unlocks_text.tag_add('search_current', pos, f'{pos}+{length}c')
        self.unlocks_text.see(pos)

    def find_unlock_next(self, _event=None):
        return self.find_unlock_match(forward=True)

    def find_unlock_previous(self, _event=None):
        return self.find_unlock_match(forward=False)

    def find_unlock_match(self, forward=True):
        if not hasattr(self, 'unlocks_text'):
            return 'break'
        if hasattr(self, 'unlocks_notebook'):
            tabs = self.unlocks_notebook.tabs()
            if tabs:
                self.unlocks_notebook.select(tabs[-1])

        term = self.unlock_search_var.get().strip()
        if not term:
            self.focus_unlock_search()
            return 'break'

        count = tk.IntVar(value=0)
        if forward:
            start = f'{self.unlock_search_current}+1c' if self.unlock_search_current else '1.0'
            pos = self.unlocks_text.search(term, start, stopindex='end', nocase=True, count=count)
            if not pos:
                pos = self.unlocks_text.search(term, '1.0', stopindex='end', nocase=True, count=count)
        else:
            start = self.unlock_search_current if self.unlock_search_current else 'end'
            pos = self.unlocks_text.search(term, start, stopindex='1.0', backwards=True, nocase=True, count=count)
            if not pos:
                pos = self.unlocks_text.search(term, 'end', stopindex='1.0', backwards=True, nocase=True, count=count)

        if pos and count.get() > 0:
            self.set_unlock_search_current(pos, count.get())
        return 'break'

    def toggle_log(self):
        if self.log_visible_var.get():
            self.log_text.grid_remove()
            self.main_frame.rowconfigure(9, weight=0)
            self.log_toggle_button.configure(text='Show Launcher Log')
            self.log_visible_var.set(False)
        else:
            self.log_text.grid()
            self.main_frame.rowconfigure(9, weight=1)
            self.log_toggle_button.configure(text='Hide Launcher Log')
            self.log_visible_var.set(True)
            self.log_text.see('end')
        self.sync_debug_completion_controls()

    def append_log(self, message, error=False):
        log_event(
            'launcher_message',
            level=logging.ERROR if error else logging.INFO,
            message=str(message),
        )
        if threading.current_thread() is not threading.main_thread():
            self.ui_queue.put(('log', (str(message), bool(error))))
            return
        self.append_log_to_widgets(message, error=error)

    def append_log_to_widgets(self, message, error=False):
        self.log_text.configure(state='normal')
        self.log_text.insert('end', f'{message}\n')
        if error:
            self.log_text.tag_add('error', 'end-2l', 'end-1c')
            self.log_text.tag_config(
                'error',
                foreground='#ff7b72' if self.dark_mode_var.get() else '#b00020',
            )
        elif 'AI Reward:' in str(message):
            self.log_text.tag_add('ai_reward', 'end-2l', 'end-1c')
            self.log_text.tag_config(
                'ai_reward',
                foreground='#ff7b72' if self.dark_mode_var.get() else '#b00020',
            )
        self.log_text.configure(state='disabled')
        if self.log_visible_var.get():
            self.log_text.see('end')
        self.status_label.config(text=f'Error: {message[:180]}' if error else message[:120])

    def clear_log(self):
        self.log_text.configure(state='normal')
        self.log_text.delete('1.0', 'end')
        self.log_text.configure(state='disabled')
