"""Shop Mode workspace widgets."""

from ._builder_dependencies import TreeTooltip, WidgetTooltip, tk, ttk
from .viewport import ScrollableViewport
from .skirmish import SkirmishFactionPicker


def _shop_label(parent, *, wraplength, **options):
    label = ttk.Label(parent, wraplength=wraplength, **options)
    current_wrap = wraplength

    def wrap_to_parent(event):
        nonlocal current_wrap
        available = min(wraplength, max(160, event.width - 20))
        if current_wrap != available:
            current_wrap = available
            label.configure(wraplength=available)

    parent.bind('<Configure>', wrap_to_parent, add='+')
    return label


def _show_shop_message(parent, variable, row, **options):
    label = _shop_label(parent, textvariable=variable, wraplength=620, **options)
    label.grid(row=row, column=0, columnspan=2, sticky='w')

    def show_if_set(*_args):
        if variable.get():
            label.grid()
        else:
            label.grid_remove()

    variable.trace_add('write', show_if_set)
    show_if_set()


def _tree(
    parent, columns, headings, *, selectmode='browse', cameos=False
):
    tree = ttk.Treeview(
        parent,
        columns=columns,
        show='tree headings' if cameos else 'headings',
        style='ShopCameo.Treeview' if cameos else 'Treeview',
        selectmode=selectmode,
        height=4 if cameos else 8,
    )
    if cameos:
        tree.heading('#0', text='Cameo')
        tree.column('#0', width=72, minwidth=72, stretch=False, anchor='center')
    for column, heading, width in headings:
        tree.heading(column, text=heading)
        tree.column(column, width=width, minwidth=min(width, 42), stretch=True)
    scrollbar = ttk.Scrollbar(parent, orient='vertical', command=tree.yview)
    tree.configure(yscrollcommand=scrollbar.set)
    tree._shop_vertical_scrollbar = scrollbar
    tree.grid(row=0, column=0, sticky='nsew')
    scrollbar.grid(row=0, column=1, sticky='ns')
    parent.columnconfigure(0, weight=1)
    parent.rowconfigure(0, weight=1)
    # A stretched Treeview retains its column widths. Do not let those widths
    # become the minimum width of the entire Shop after shrinking the window.
    parent.configure(width=1, height=tree.winfo_reqheight())
    parent.grid_propagate(False)

    def resize_parent():
        # Theme setup can change cameo row heights after this tree is built.
        parent.configure(height=tree.winfo_reqheight())

    def schedule_resize(_event=None):
        tree.after_idle(resize_parent)

    tree.bind('<Map>', schedule_resize, add='+')
    tree.bind('<<ThemeChanged>>', schedule_resize, add='+')
    schedule_resize()
    return tree


def _build_loadout_upgrade_view(self, parent):
    frame = ttk.Frame(parent, padding=8)
    self.shop_loadout_upgrades_frame = frame
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(2, weight=1)

    header = ttk.Frame(frame)
    header.grid(row=0, column=0, sticky='ew', pady=(0, 6))
    self.shop_loadout_upgrade_back_button = ttk.Button(
        header,
        text='Back to Current Loadout',
        command=self.show_shop_loadout,
    )
    self.shop_loadout_upgrade_back_button.pack(side='left', padx=(0, 10))
    ttk.Label(header, text='Upgrade:').pack(side='left')
    self.shop_loadout_upgrade_target_var = tk.StringVar(value='')
    ttk.Label(
        header,
        textvariable=self.shop_loadout_upgrade_target_var,
        style='Shop.Help.TLabel',
    ).pack(side='left', padx=(5, 0))

    self.shop_loadout_upgrade_help_var = tk.StringVar(value='')
    _shop_label(
        frame,
        textvariable=self.shop_loadout_upgrade_help_var,
        style='Shop.Help.TLabel',
        wraplength=850,
    ).grid(row=1, column=0, sticky='w', pady=(0, 6))

    tree_frame = ttk.Frame(frame)
    tree_frame.grid(row=2, column=0, sticky='nsew')
    self.shop_loadout_upgrade_tree = _tree(
        tree_frame,
        ('name', 'tier', 'state', 'price'),
        (
            ('name', 'Effect', 480),
            ('tier', 'Type / Tier', 100),
            ('state', 'State', 155),
            ('price', 'Price', 160),
        ),
        cameos=True,
    )
    self.shop_loadout_upgrade_tree.bind(
        '<<TreeviewSelect>>', self.refresh_loadout_upgrade_purchase_button
    )
    self.shop_loadout_upgrade_tree.bind(
        '<Double-1>', self.buy_selected_loadout_upgrade
    )
    self.shop_loadout_upgrade_tooltip_view = TreeTooltip(
        self.shop_loadout_upgrade_tree,
        self.shop_loadout_upgrade_tooltip,
    )
    loadout_upgrade_actions = ttk.Frame(frame)
    loadout_upgrade_actions.grid(row=3, column=0, sticky='e', pady=(7, 0))
    self.shop_loadout_upgrade_purchase_button = ttk.Button(
        loadout_upgrade_actions,
        text='Purchase Selected',
        command=self.buy_selected_loadout_upgrade,
        state='disabled',
    )
    self.shop_loadout_upgrade_purchase_button.pack(side='left')
    self.shop_loadout_upgrade_max_button = ttk.Button(
        loadout_upgrade_actions,
        text='Buy Max',
        command=lambda: self.buy_selected_loadout_upgrade(buy_max=True),
        state='disabled',
    )
    self.shop_loadout_upgrade_max_button.pack(side='left', padx=(8, 0))
    frame.grid(row=0, column=0, sticky='nsew')
    frame.grid_remove()


def build_shop_tab(self, workspace_tabs):
    tab = ttk.Frame(workspace_tabs)
    self.shop_tab = tab
    tab.columnconfigure(0, weight=1)
    tab.rowconfigure(1, weight=1)

    viewport = ScrollableViewport(
        tab, background=self.ui_palette()['canvas'], padding=8, horizontal=False
    )
    self.shop_viewport = viewport
    viewport.grid(row=1, column=0, columnspan=2, sticky='nsew')
    canvas = viewport.canvas
    self.shop_canvas = canvas
    content = viewport.content
    self.shop_content_frame = content
    content.columnconfigure(0, weight=1)
    content.rowconfigure(3, weight=1)
    self.shop_canvas_window = viewport.window

    # Keep run status and balances visible while the Shop body scrolls.
    header = ttk.Frame(tab, padding=(8, 8, 8, 0))
    self.shop_header_frame = header
    header.grid(row=0, column=0, columnspan=2, sticky='ew')
    for column in range(6):
        header.columnconfigure(column, weight=1)
    header_items = (
        (self.shop_stage_var, 'Shop.Stage.TLabel'),
        (self.shop_status_var, 'Shop.Status.TLabel'),
        (self.shop_run_coins_var, 'Shop.Ore.TLabel'),
        (self.shop_meta_coins_var, 'Shop.Gem.TLabel'),
        (self.shop_rerolls_var, 'Shop.Reroll.TLabel'),
        (self.shop_difficulty_var, 'Shop.Status.TLabel'),
    )
    self.shop_header_labels = []
    for column, (variable, label_style) in enumerate(header_items):
        label = ttk.Label(
            header,
            textvariable=variable,
            font=('Segoe UI', 10, 'bold'),
            style=label_style,
        )
        label.grid(row=0, column=column, sticky='w', padx=(0, 10))
        self.shop_header_labels.append(label)
    self.shop_status_label = self.shop_header_labels[1]

    run_ended = ttk.Frame(content, padding=(18, 24))
    self.shop_run_ended_frame = run_ended
    run_ended.columnconfigure(0, weight=1)
    self.shop_run_ended_title_var = tk.StringVar(value='RUN ENDED')
    self.shop_run_ended_title_label = ttk.Label(
        run_ended,
        textvariable=self.shop_run_ended_title_var,
        font=('Segoe UI', 18, 'bold'),
        style='Error.TLabel',
        anchor='center',
    )
    self.shop_run_ended_title_label.grid(row=0, column=0, sticky='ew')
    self.shop_run_ended_detail_var = tk.StringVar(value='')
    _shop_label(
        run_ended,
        wraplength=620,
        textvariable=self.shop_run_ended_detail_var,
        font=('Segoe UI', 11, 'bold'),
        justify='center',
        anchor='center',
    ).grid(row=1, column=0, sticky='ew', pady=(8, 16))
    run_ended_buttons = ttk.Frame(run_ended)
    run_ended_buttons.grid(row=2, column=0)
    self.shop_start_new_run_button = ttk.Button(
        run_ended_buttons,
        text='Start New Run',
        command=self.start_shop_run,
        style='Shop.StartNewRun.TButton',
    )
    self.shop_start_new_run_button.pack(side='left', padx=(0, 8))
    self.shop_start_endless_button = ttk.Button(
        run_ended_buttons,
        text='Start Endless Mode',
        command=self.start_shop_endless,
        style='Shop.StartNewRun.TButton',
    )
    self.shop_start_endless_button.pack(side='left')
    run_ended.grid(row=1, column=0, sticky='ew')
    run_ended.grid_remove()

    choices = ttk.LabelFrame(content, text='Mission Choices', padding=8)
    self.shop_choices_frame = choices
    choices.grid(row=1, column=0, sticky='ew')
    for column in range(3):
        choices.columnconfigure(column, weight=1, uniform='shop_missions')
    self.shop_mission_cards = []
    for index in range(3):
        card = ttk.LabelFrame(choices, text=f'Choice {index + 1}', padding=8)
        card.grid(row=0, column=index, sticky='nsew', padx=(0 if index == 0 else 4, 0))
        detail_frame = ttk.Frame(card)
        detail_frame.grid(row=0, column=0, sticky='nsew', pady=(0, 7))
        detail_frame.columnconfigure(0, weight=1)
        detail_frame.rowconfigure(0, weight=1)
        detail_canvas = tk.Canvas(
            detail_frame,
            width=1,
            height=290,
            borderwidth=0,
            highlightthickness=0,
            background=self.ui_palette()['background'],
        )
        detail_scrollbar = ttk.Scrollbar(
            detail_frame, orient='vertical', command=detail_canvas.yview
        )
        detail_canvas.configure(yscrollcommand=detail_scrollbar.set)
        detail_canvas.grid(row=0, column=0, sticky='nsew')
        detail_scrollbar.grid(row=0, column=1, sticky='ns')
        detail_content = ttk.Frame(detail_canvas)
        detail_content.columnconfigure(0, weight=1)
        detail_window = detail_canvas.create_window(
            (0, 0), window=detail_content, anchor='nw'
        )
        detail_content.bind(
            '<Configure>',
            lambda _event, canvas=detail_canvas: canvas.configure(
                scrollregion=canvas.bbox('all')
            ),
            add='+',
        )

        def scroll_card(event, canvas=detail_canvas):
            first, last = canvas.yview()
            direction = (
                -1 if getattr(event, 'num', None) == 4 else
                1 if getattr(event, 'num', None) == 5 else
                -1 if event.delta > 0 else 1
            )
            if first == 0.0 and last == 1.0:
                return None
            if direction < 0 and first == 0.0:
                return None
            if direction > 0 and last == 1.0:
                return None
            canvas.yview_scroll(direction * 3, 'units')
            return 'break'

        name_var = tk.StringVar(value='No mission')
        detail_var = tk.StringVar(value='')
        difficulty_var = tk.StringVar(value='')
        reward_var = tk.StringVar(value='')
        effect_var = tk.StringVar(value='')
        enemy_buffs_var = tk.StringVar(value='')
        name_label = ttk.Label(
            detail_content,
            textvariable=name_var,
            font=('Segoe UI', 10, 'bold'),
            justify='left',
        )
        name_label.grid(row=0, column=0, sticky='ew')
        detail_label = ttk.Label(
            detail_content,
            textvariable=detail_var,
            style='Muted.TLabel',
            justify='left',
        )
        detail_label.grid(row=1, column=0, sticky='ew', pady=(4, 0))
        difficulty_label = ttk.Label(
            detail_content,
            textvariable=difficulty_var,
            style='Shop.Difficulty.Casual.TLabel',
            font=('Segoe UI', 10, 'bold'),
        )
        difficulty_label.grid(row=2, column=0, sticky='w', pady=(5, 2))
        reward_label = ttk.Label(
            detail_content,
            textvariable=reward_var,
            style='Shop.Reward.TLabel',
            justify='left',
        )
        reward_label.grid(row=3, column=0, sticky='ew', pady=(3, 7))
        effect_label = ttk.Label(
            detail_content,
            textvariable=effect_var,
            style='Shop.Help.TLabel',
            wraplength=330,
            justify='left',
        )
        effect_label.grid(row=4, column=0, sticky='ew', pady=(0, 7))
        enemy_buffs_label = ttk.Label(
            detail_content,
            textvariable=enemy_buffs_var,
            style='Shop.EnemyBuff.TLabel',
            wraplength=330,
            justify='left',
        )
        enemy_buffs_label.grid(row=5, column=0, sticky='ew', pady=(0, 4))
        detail_labels = (
            name_label, detail_label, difficulty_label, reward_label,
            effect_label, enemy_buffs_label,
        )

        def resize_card_details(
            event, canvas=detail_canvas, window=detail_window,
            labels=detail_labels,
        ):
            canvas.itemconfigure(window, width=event.width)
            wraplength = max(1, event.width - 12)
            for label in labels:
                label.configure(wraplength=wraplength)

        detail_canvas.bind('<Configure>', resize_card_details, add='+')
        for widget in (
            detail_canvas, detail_content, name_label, detail_label,
            difficulty_label, reward_label, effect_label, enemy_buffs_label,
        ):
            for sequence in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
                widget.bind(sequence, scroll_card, add='+')
        launch_button = ttk.Button(
            card,
            text='Launch This Mission',
            command=lambda selected=index: self.launch_shop_mission(selected),
            state='disabled',
            style='Launch.TButton',
        )
        faction_picker = SkirmishFactionPicker(card, self)
        faction_picker.grid(row=1, column=0, sticky='ew', pady=(5, 5))
        faction_picker.grid_remove()
        launch_button.grid(row=2, column=0, sticky='ew')
        mission_actions = ttk.Frame(card)
        mission_actions.grid(row=3, column=0, sticky='ew', pady=(5, 0))
        mission_actions.columnconfigure(0, weight=1)
        mission_actions.columnconfigure(1, weight=1)
        reroll_button = ttk.Button(
            mission_actions,
            text='Reroll This Mission',
            command=lambda selected=index: self.reroll_shop_mission(selected),
            state='disabled',
        )
        reroll_button.grid(row=0, column=0, sticky='ew', padx=(0, 3))
        ease_button = ttk.Button(
            mission_actions,
            text='Ease Difficulty',
            command=lambda selected=index: self.ease_shop_mission(selected),
            state='disabled',
        )
        ease_button.grid(row=0, column=1, sticky='ew', padx=(3, 0))
        card.columnconfigure(0, weight=1)
        card.rowconfigure(0, weight=1)
        tooltip = WidgetTooltip(card, '')
        self.shop_mission_cards.append({
            'frame': card,
            'name': name_var,
            'name_label': name_label,
            'detail': detail_var,
            'detail_label': detail_label,
            'difficulty': difficulty_var,
            'difficulty_label': difficulty_label,
            'reward': reward_var,
            'reward_label': reward_label,
            'effect': effect_var,
            'effect_label': effect_label,
            'enemy_buffs': enemy_buffs_var,
            'enemy_buffs_label': enemy_buffs_label,
            'detail_canvas': detail_canvas,
            'launch_button': launch_button,
            'faction_picker': faction_picker,
            'reroll_button': reroll_button,
            'ease_button': ease_button,
            'tooltip': tooltip,
            'code': '',
        })

    actions = ttk.Frame(content)
    self.shop_actions_frame = actions
    actions.grid(row=2, column=0, sticky='ew', pady=8)
    self.shop_give_up_button = ttk.Button(
        actions,
        text='Give Up Run',
        state='disabled',
        style='Danger.TButton',
        command=self.give_up_shop_run,
    )
    actions.columnconfigure(0, weight=1)
    self.shop_give_up_button.grid(row=0, column=0, sticky='w')
    self.shop_production_restriction_var = tk.StringVar(value='')
    _show_shop_message(
        actions, self.shop_production_restriction_var, 2, style='Shop.Help.TLabel'
    )
    self.shop_reset_profile_button = ttk.Button(
        actions,
        text='Reset Profile…',
        command=self.reset_shop_profile,
        style='Danger.TButton',
    )
    self.shop_reset_profile_button.grid(row=0, column=1, sticky='e')
    _show_shop_message(actions, self.shop_message_var, 3)

    panels = ttk.Notebook(content, style='Unlocks.TNotebook')
    self.shop_panels = panels
    panels.grid(row=3, column=0, sticky='nsew')
    panels.bind('<<NotebookTabChanged>>', self.refresh_visible_shop_panel, add='+')

    run_shop = ttk.Frame(panels, padding=8)
    self.shop_run_panel = run_shop
    panels.add(run_shop, text='Current Run Shop')
    run_shop.columnconfigure(0, weight=1)
    run_shop.rowconfigure(2, weight=1)
    filters = ttk.Frame(run_shop)
    filters.grid(row=0, column=0, sticky='ew', pady=(0, 6))
    filters.columnconfigure(0, weight=1)
    self.shop_catalogue_back_button = ttk.Button(
        filters,
        text='Back to All Offers',
        command=self.show_shop_offers,
    )
    self.shop_buff_target_frame = ttk.Frame(filters)
    self.shop_buff_target_label = ttk.Label(
        self.shop_buff_target_frame, text='Upgrade unit:'
    )
    self.shop_buff_target_label.pack(side='left')
    self.shop_buff_target_value = _shop_label(
        self.shop_buff_target_frame,
        textvariable=self.shop_buff_target_var,
        wraplength=270,
        style='Shop.Help.TLabel',
    )
    self.shop_buff_target_value.pack(side='left', padx=(5, 10))
    self.shop_access_view_frame = ttk.Frame(filters)
    ttk.Label(self.shop_access_view_frame, text='Show:').pack(side='left')
    self.shop_access_view_combo = ttk.Combobox(
        self.shop_access_view_frame,
        textvariable=self.shop_access_view_var,
        values=('Available', 'Owned'),
        state='readonly',
        width=10,
    )
    self.shop_access_view_combo.pack(side='left', padx=(5, 10))
    self.shop_access_view_combo.bind(
        '<<ComboboxSelected>>', self.refresh_shop_catalogue
    )
    self.shop_access_view_frame.grid(row=0, column=0, sticky='w', pady=(0, 4))
    query = ttk.Frame(filters)
    query.grid(row=2, column=0, columnspan=2, sticky='ew')
    query.columnconfigure(1, weight=1)
    ttk.Label(query, text='Search:').grid(row=0, column=0, sticky='w')
    ttk.Entry(query, textvariable=self.shop_search_var, width=1).grid(
        row=0, column=1, sticky='ew', padx=(5, 0)
    )
    ttk.Label(query, text='Sort:').grid(row=0, column=2, padx=(10, 0))
    sort_box = ttk.Combobox(
        query,
        textvariable=self.shop_sort_var,
        values=('Name', 'Tier', 'Price', 'Status'),
        state='readonly',
        width=9,
    )
    sort_box.grid(row=0, column=3, padx=(5, 0))
    sort_box.bind('<<ComboboxSelected>>', self.refresh_shop_catalogue)
    self.shop_catalogue_help_var = tk.StringVar(value='')
    _shop_label(
        run_shop,
        textvariable=self.shop_catalogue_help_var,
        style='Shop.Help.TLabel',
        wraplength=620,
    ).grid(row=1, column=0, sticky='w', pady=(0, 6))
    run_tree_frame = ttk.Frame(run_shop)
    run_tree_frame.grid(row=2, column=0, sticky='nsew')
    self.shop_catalogue_tree = _tree(
        run_tree_frame,
        ('name', 'tier', 'state', 'price', 'upgrades'),
        (
            ('name', 'Reward', 270),
            ('tier', 'Type / Tier', 90),
            ('state', 'State', 155),
            ('price', 'Price', 160),
            ('upgrades', 'Upgrades', 145),
        ),
        cameos=True,
    )
    self.shop_catalogue_tree.column('upgrades', anchor='center')
    self.shop_catalogue_tree.bind(
        '<Double-1>', self.activate_selected_shop_reward
    )
    self.configure_shop_embedded_button_tree(
        self.shop_catalogue_tree, '_shop_catalogue_upgrade_buttons'
    )
    self.shop_catalogue_tree.bind(
        '<<TreeviewSelect>>', self.refresh_shop_purchase_buttons
    )
    self.shop_catalogue_tooltip_view = TreeTooltip(
        self.shop_catalogue_tree, self.shop_catalogue_tooltip
    )
    shop_action_row = ttk.Frame(run_shop)
    shop_action_row.grid(row=3, column=0, sticky='e', pady=(7, 0))
    self.shop_stock_lock_button = ttk.Button(
        shop_action_row,
        text='Lock Selected Offer',
        command=self.lock_selected_shop_offer,
        state='disabled',
    )
    self.shop_stock_lock_button.grid(row=1, column=0, padx=(0, 8))
    self.shop_purchase_button = ttk.Button(
        shop_action_row,
        text='Purchase Selected',
        command=self.buy_selected_shop_reward,
        state='disabled',
    )
    self.shop_purchase_button.grid(row=1, column=1, padx=(0, 8))
    self.shop_purchase_max_button = ttk.Button(
        shop_action_row,
        text='Buy Max',
        command=lambda: self.buy_selected_shop_reward(buy_max=True),
        state='disabled',
    )
    self.shop_purchase_max_button.grid(row=1, column=2)

    loadout = ttk.Frame(panels, padding=8)
    self.shop_loadout_panel = loadout
    panels.add(loadout, text='Current Loadout')
    loadout.rowconfigure(0, weight=1)
    loadout.columnconfigure(0, weight=1)
    loadout_overview = ttk.Frame(loadout)
    self.shop_loadout_overview_frame = loadout_overview
    loadout_overview.grid(row=0, column=0, sticky='nsew')
    loadout_overview.rowconfigure(1, weight=1)
    loadout_overview.columnconfigure(0, weight=1)
    loadout_help = ttk.Frame(loadout_overview)
    loadout_help.grid(row=0, column=0, sticky='ew', pady=(0, 6))
    loadout_help.columnconfigure(0, weight=1)
    _shop_label(
        loadout_help,
        wraplength=820,
        text=(
            'Every owned unit can be upgraded. Use its Open Upgrades button.'
        ),
        style='Shop.Help.TLabel',
    ).grid(row=0, column=0, columnspan=2, sticky='w')
    self.shop_loadout_upgrade_button = ttk.Button(
        loadout_help,
        text='Browse Owned Unit Upgrades',
        command=self.browse_owned_unit_upgrades,
        style='Launch.TButton',
        state='disabled',
    )
    self.shop_loadout_upgrade_button.grid(row=1, column=1, sticky='e', pady=(6, 0))
    loadout_search = ttk.Frame(loadout_help)
    loadout_search.grid(
        row=1, column=0, sticky='ew', padx=(0, 8), pady=(6, 0)
    )
    ttk.Label(loadout_search, text='Search:').pack(side='left')
    ttk.Entry(
        loadout_search, textvariable=self.shop_loadout_search_var, width=1
    ).pack(side='left', fill='x', expand=True, padx=(6, 0))
    loadout_tree_frame = ttk.Frame(loadout_overview)
    loadout_tree_frame.grid(row=1, column=0, sticky='nsew')
    self.shop_loadout_tree = _tree(
        loadout_tree_frame,
        ('source', 'item', 'buffs', 'upgrades'),
        (
            ('source', 'Source', 170),
            ('item', 'Active Item', 380),
            ('buffs', 'Attached Buffs', 150),
            ('upgrades', 'Upgrades', 150),
        ),
        cameos=True,
    )
    self.shop_loadout_tree.column('upgrades', anchor='center')
    self.configure_shop_embedded_button_tree(
        self.shop_loadout_tree, '_shop_loadout_upgrade_buttons'
    )
    self.shop_loadout_tooltip_view = TreeTooltip(
        self.shop_loadout_tree, self.shop_loadout_tooltip
    )
    self.shop_loadout_tree.bind(
        '<Double-1>', self.view_selected_loadout_buffs
    )
    _build_loadout_upgrade_view(self, loadout)

    permanent = ttk.Frame(panels, padding=8)
    self.shop_permanent_panel = permanent
    panels.add(permanent, text='Permanent Unlocks')
    permanent.columnconfigure(0, weight=1)
    permanent.rowconfigure(1, weight=1)
    permanent_search = ttk.Frame(permanent)
    permanent_search.grid(row=0, column=0, sticky='ew', pady=(0, 6))
    permanent_search.columnconfigure(1, weight=1)
    ttk.Label(
        permanent_search, text='Search:'
    ).grid(
        row=0, column=0, sticky='w', padx=(0, 6)
    )
    ttk.Entry(
        permanent_search, textvariable=self.shop_permanent_search_var, width=1
    ).grid(row=0, column=1, sticky='ew')
    permanent_tabs = ttk.Notebook(permanent, style='Unlocks.TNotebook')
    self.shop_permanent_tabs = permanent_tabs
    permanent_tabs.grid(row=1, column=0, sticky='nsew')

    permanent_units = ttk.Frame(permanent_tabs, padding=8)
    self.shop_permanent_units_panel = permanent_units
    permanent_tabs.add(permanent_units, text='Units')
    permanent_units.columnconfigure(0, weight=1)
    permanent_units.rowconfigure(1, weight=1)
    permanent_unit_filter = ttk.Frame(permanent_units)
    permanent_unit_filter.grid(row=0, column=0, sticky='w', pady=(0, 6))
    ttk.Label(permanent_unit_filter, text='Show units:').pack(side='left')
    for label in ('All', 'Not Owned', 'Owned'):
        ttk.Radiobutton(
            permanent_unit_filter,
            text=label,
            value=label,
            variable=self.shop_permanent_unit_filter_var,
            command=self._refresh_permanent_shop,
        ).pack(side='left', padx=(8, 0))
    unit_frame = ttk.Frame(permanent_units)
    unit_frame.grid(row=1, column=0, sticky='nsew')
    self.shop_permanent_unit_tree = _tree(
        unit_frame,
        ('name', 'tier', 'state', 'price'),
        (
            ('name', 'Unit', 300), ('tier', 'Tier', 80),
            ('state', 'State', 160), ('price', 'Price', 90),
        ),
        cameos=True,
    )
    self.shop_permanent_unit_tree.bind(
        '<<TreeviewSelect>>', self.refresh_permanent_purchase_buttons
    )
    self.shop_permanent_tooltip_view = TreeTooltip(
        self.shop_permanent_unit_tree, self.shop_permanent_tooltip
    )
    self.shop_permanent_unit_info_var = tk.StringVar(
        value='Select a unit to see its permanent price and availability.'
    )
    _shop_label(
        permanent_units,
        textvariable=self.shop_permanent_unit_info_var,
        wraplength=620,
        justify='left',
    ).grid(row=2, column=0, sticky='w', pady=(7, 4))
    permanent_unit_actions = ttk.Frame(permanent_units)
    permanent_unit_actions.grid(row=3, column=0, sticky='ew')
    self.shop_permanent_unit_buffs_button = ttk.Button(
        permanent_unit_actions,
        text='View Buffs for Owned Unit',
        command=self.open_selected_permanent_unit_buffs,
        state='disabled',
    )
    self.shop_permanent_unit_buffs_button.pack(side='left')
    self.shop_permanent_unit_button = ttk.Button(
        permanent_unit_actions,
        text='Select a Unit',
        command=self.buy_selected_permanent_unit,
        state='disabled',
    )
    self.shop_permanent_unit_button.pack(side='right')

    permanent_powers = ttk.Frame(permanent_tabs, padding=8)
    self.shop_permanent_powers_panel = permanent_powers
    permanent_tabs.add(permanent_powers, text='Powers')
    permanent_powers.columnconfigure(0, weight=1)
    permanent_powers.rowconfigure(1, weight=1)
    permanent_power_filter = ttk.Frame(permanent_powers)
    permanent_power_filter.grid(row=0, column=0, sticky='w', pady=(0, 6))
    ttk.Label(permanent_power_filter, text='Show powers:').pack(side='left')
    for label in ('All', 'Not Owned', 'Owned'):
        ttk.Radiobutton(
            permanent_power_filter,
            text=label,
            value=label,
            variable=self.shop_permanent_power_filter_var,
            command=self._refresh_permanent_shop,
        ).pack(side='left', padx=(8, 0))
    power_frame = ttk.Frame(permanent_powers)
    power_frame.grid(row=1, column=0, sticky='nsew')
    self.shop_permanent_power_tree = _tree(
        power_frame,
        ('name', 'type', 'state', 'price'),
        (
            ('name', 'Superweapon / Power', 300),
            ('type', 'Type', 100),
            ('state', 'State', 160),
            ('price', 'Price', 90),
        ),
        cameos=True,
    )
    self.shop_permanent_power_tree.bind(
        '<<TreeviewSelect>>', self.refresh_permanent_power_button
    )
    self.shop_permanent_power_tooltip_view = TreeTooltip(
        self.shop_permanent_power_tree, self.shop_permanent_power_tooltip
    )
    self.shop_permanent_power_info_var = tk.StringVar(
        value='Select a superweapon or support power.'
    )
    _shop_label(
        permanent_powers,
        textvariable=self.shop_permanent_power_info_var,
        wraplength=620,
        justify='left',
    ).grid(row=2, column=0, sticky='w', pady=(7, 4))
    permanent_power_actions = ttk.Frame(permanent_powers)
    permanent_power_actions.grid(row=3, column=0, sticky='ew')
    self.shop_permanent_power_buffs_button = ttk.Button(
        permanent_power_actions,
        text='View Buffs for Owned Power',
        command=self.open_selected_permanent_power_buffs,
        state='disabled',
    )
    self.shop_permanent_power_buffs_button.pack(side='left')
    self.shop_permanent_power_button = ttk.Button(
        permanent_power_actions,
        text='Select a Power',
        command=self.buy_selected_permanent_power,
        state='disabled',
    )
    self.shop_permanent_power_button.pack(side='right')

    permanent_upgrades = ttk.Frame(permanent_tabs, padding=8)
    self.shop_permanent_upgrades_panel = permanent_upgrades
    permanent_tabs.add(permanent_upgrades, text='Upgrades')
    permanent_upgrades.columnconfigure(0, weight=1)
    permanent_upgrades.rowconfigure(0, weight=1)
    upgrade_frame = ttk.Frame(permanent_upgrades)
    upgrade_frame.grid(row=0, column=0, sticky='nsew')
    self.shop_upgrade_tree = _tree(
        upgrade_frame,
        ('name', 'decrease', 'level', 'increase', 'state', 'price'),
        (
            ('name', 'Upgrade', 230),
            ('decrease', '', 38),
            ('level', 'Level', 80),
            ('increase', '', 38),
            ('state', 'State', 130),
            ('price', 'Next Price', 90),
        ),
    )
    self.shop_upgrade_tree.column('decrease', stretch=False, anchor='center')
    self.shop_upgrade_tree.column('level', stretch=False, anchor='center')
    self.shop_upgrade_tree.column('increase', stretch=False, anchor='center')
    self.shop_upgrade_tree.bind(
        '<Button-1>', self.on_shop_upgrade_tree_click
    )
    self.shop_upgrade_tree.bind(
        '<Double-1>', self.on_shop_upgrade_tree_double_click
    )
    self.shop_upgrade_tooltip_view = TreeTooltip(
        self.shop_upgrade_tree, self.shop_upgrade_tooltip
    )
    permanent_buffs = ttk.Frame(permanent_tabs, padding=8)
    self.shop_permanent_buffs_panel = permanent_buffs
    permanent_tabs.add(permanent_buffs, text='Permanent Unit Buffs')
    permanent_buffs.columnconfigure(0, weight=1)
    permanent_buffs.rowconfigure(2, weight=1)
    _shop_label(
        permanent_buffs,
        text=(
            '1. Buy a unit on Units. 2. Select it below. 3. Buy lasting buff '
            'stacks with Gems. Buffs apply when that unit becomes available '
            'in a run, including purchases with Ore. Between runs, buy or refund '
            'one stack for its full Gem price. '
            'Buy Max purchases as many stacks of the selected buff '
            'as your Gems and its stack limit allow.'
        ),
        style='Shop.Help.TLabel',
        wraplength=620,
    ).grid(row=0, column=0, sticky='w', pady=(0, 6))
    permanent_buff_filter = ttk.Frame(permanent_buffs)
    permanent_buff_filter.grid(row=1, column=0, sticky='ew', pady=(0, 6))
    ttk.Label(permanent_buff_filter, text='Selected unit:').pack(side='left')
    self.shop_permanent_buff_target_label = ttk.Label(
        permanent_buff_filter,
        textvariable=self.shop_permanent_buff_target_var,
        style='Shop.Help.TLabel',
    )
    self.shop_permanent_buff_target_label.pack(side='left', padx=(6, 12))
    ttk.Button(
        permanent_buff_filter,
        text='Choose from Units',
        command=self.show_shop_permanent_units,
    ).pack(side='left')
    permanent_buff_tree_frame = ttk.Frame(permanent_buffs)
    permanent_buff_tree_frame.grid(row=2, column=0, sticky='nsew')
    self.shop_permanent_buff_tree = _tree(
        permanent_buff_tree_frame,
        ('effect', 'decrease', 'stacks', 'increase', 'state', 'price'),
        (
            ('effect', 'Permanent Effect', 380),
            ('decrease', '', 38),
            ('stacks', 'Stacks', 90),
            ('increase', '', 38),
            ('state', 'State', 160),
            ('price', 'Next Price', 100),
        ),
        cameos=True,
    )
    self.shop_permanent_buff_tree.column('decrease', stretch=False, anchor='center')
    self.shop_permanent_buff_tree.column('increase', stretch=False, anchor='center')
    self.shop_permanent_buff_tree.bind(
        '<Button-1>', self.on_shop_permanent_buff_tree_click
    )
    self.shop_permanent_buff_tree.bind(
        '<<TreeviewSelect>>', self.refresh_permanent_buff_button
    )
    self.shop_permanent_buff_info_var = tk.StringVar(
        value='Select a permanently unlocked unit, then choose a buff.'
    )
    _shop_label(
        permanent_buffs,
        textvariable=self.shop_permanent_buff_info_var,
        wraplength=620,
        justify='left',
    ).grid(row=3, column=0, sticky='w', pady=(7, 4))
    permanent_buff_actions = ttk.Frame(permanent_buffs)
    permanent_buff_actions.grid(row=4, column=0, sticky='e')
    self.shop_permanent_buff_button = ttk.Button(
        permanent_buff_actions,
        text='Select a Permanent Buff',
        command=self.buy_selected_permanent_buff,
        state='disabled',
    )
    self.shop_permanent_buff_button.pack(side='left')
    self.shop_permanent_buff_max_button = ttk.Button(
        permanent_buff_actions,
        text='Buy Max',
        command=lambda: self.buy_selected_permanent_buff(buy_max=True),
        state='disabled',
    )
    self.shop_permanent_buff_max_button.pack(side='left', padx=(8, 0))
    permanent_power_buffs = ttk.Frame(permanent_tabs, padding=8)
    self.shop_permanent_power_buffs_panel = permanent_power_buffs
    permanent_tabs.add(permanent_power_buffs, text='Permanent Power Buffs')
    permanent_power_buffs.columnconfigure(0, weight=1)
    permanent_power_buffs.rowconfigure(2, weight=1)
    _shop_label(
        permanent_power_buffs,
        text=(
            '1. Buy a power on Powers. 2. Select it below. 3. Buy lasting '
            'buff stacks with Gems. Buffs apply whenever that power is '
            'active in a future run. Between runs, use arrows to buy or refund one stack for its full Gem price. '
            'Buy Max purchases as many stacks of the selected buff '
            'as your Gems and its stack limit allow.'
        ),
        style='Shop.Help.TLabel',
        wraplength=620,
    ).grid(row=0, column=0, sticky='w', pady=(0, 6))
    permanent_power_buff_filter = ttk.Frame(permanent_power_buffs)
    permanent_power_buff_filter.grid(
        row=1, column=0, sticky='ew', pady=(0, 6)
    )
    ttk.Label(
        permanent_power_buff_filter, text='Selected power:'
    ).pack(side='left')
    self.shop_permanent_power_buff_target_label = ttk.Label(
        permanent_power_buff_filter,
        textvariable=self.shop_permanent_power_buff_target_var,
        style='Shop.Help.TLabel',
    )
    self.shop_permanent_power_buff_target_label.pack(
        side='left', padx=(6, 12)
    )
    ttk.Button(
        permanent_power_buff_filter,
        text='Choose from Powers',
        command=self.show_shop_permanent_powers,
    ).pack(side='left')
    permanent_power_buff_tree_frame = ttk.Frame(permanent_power_buffs)
    permanent_power_buff_tree_frame.grid(row=2, column=0, sticky='nsew')
    self.shop_permanent_power_buff_tree = _tree(
        permanent_power_buff_tree_frame,
        ('effect', 'decrease', 'stacks', 'increase', 'state', 'price'),
        (
            ('effect', 'Permanent Effect', 380),
            ('decrease', '', 38),
            ('stacks', 'Stacks', 90),
            ('increase', '', 38),
            ('state', 'State', 160),
            ('price', 'Next Price', 100),
        ),
        cameos=True,
    )
    self.shop_permanent_power_buff_tree.column(
        'decrease', stretch=False, anchor='center'
    )
    self.shop_permanent_power_buff_tree.column(
        'increase', stretch=False, anchor='center'
    )
    self.shop_permanent_power_buff_tree.bind(
        '<Button-1>', self.on_shop_permanent_power_buff_tree_click
    )
    self.shop_permanent_power_buff_tree.bind(
        '<<TreeviewSelect>>', self.refresh_permanent_power_buff_button
    )
    self.shop_permanent_power_buff_info_var = tk.StringVar(
        value='Select a permanently unlocked power, then choose a buff.'
    )
    _shop_label(
        permanent_power_buffs,
        textvariable=self.shop_permanent_power_buff_info_var,
        wraplength=620,
        justify='left',
    ).grid(row=3, column=0, sticky='w', pady=(7, 4))
    permanent_power_buff_actions = ttk.Frame(permanent_power_buffs)
    permanent_power_buff_actions.grid(row=4, column=0, sticky='e')
    self.shop_permanent_power_buff_button = ttk.Button(
        permanent_power_buff_actions,
        text='Select a Permanent Power Buff',
        command=self.buy_selected_permanent_power_buff,
        state='disabled',
    )
    self.shop_permanent_power_buff_button.pack(side='left')
    self.shop_permanent_power_buff_max_button = ttk.Button(
        permanent_power_buff_actions,
        text='Buy Max',
        command=lambda: self.buy_selected_permanent_power_buff(buy_max=True),
        state='disabled',
    )
    self.shop_permanent_power_buff_max_button.pack(side='left', padx=(8, 0))

    ap_purchases = ttk.Frame(panels, padding=8)
    self.shop_ap_panel = ap_purchases
    ap_purchases.columnconfigure(0, weight=1)
    ap_purchases.rowconfigure(1, weight=1)
    _shop_label(
        ap_purchases,
        textvariable=self.shop_ap_purchase_status_var,
        wraplength=620,
    ).grid(row=0, column=0, sticky='w', pady=(0, 6))
    ap_purchase_frame = ttk.Frame(ap_purchases)
    ap_purchase_frame.grid(row=1, column=0, sticky='nsew')
    self.shop_ap_purchase_tree = _tree(
        ap_purchase_frame,
        ('purchase', 'item', 'recipient', 'status', 'cost'),
        (
            ('purchase', 'Purchase', 75),
            ('item', 'Archipelago Item', 230),
            ('recipient', 'Recipient / World', 180),
            ('status', 'Status', 210),
            ('cost', 'Gem Cost', 80),
        ),
        cameos=True,
    )
    self.shop_ap_purchase_tree.bind(
        '<Double-1>', self.buy_selected_archipelago_purchase
    )
    self.shop_ap_purchase_tree.bind(
        '<<TreeviewSelect>>', self.refresh_archipelago_purchase_button
    )
    self.shop_ap_purchase_button = ttk.Button(
        ap_purchases,
        text='Buy Generated Check',
        command=self.buy_selected_archipelago_purchase,
        state='disabled',
    )
    self.shop_ap_purchase_button.grid(row=2, column=0, sticky='e', pady=(7, 0))

    summary = ttk.Frame(panels, padding=12)
    self.shop_summary_panel = summary
    panels.add(summary, text='Run Summary')
    summary.columnconfigure(0, weight=1)
    summary.rowconfigure(0, weight=1)
    palette = self.ui_palette()
    summary_text = tk.Text(
        summary, width=1, height=8, wrap='word', state='disabled',
        font=('Consolas', 10), relief='flat', highlightthickness=0,
        padx=6, pady=6, background=palette['field'],
        foreground=palette['foreground'], selectbackground=palette['select'],
        selectforeground=palette['select_foreground'],
    )
    self.shop_summary_text = summary_text
    summary_scrollbar = ttk.Scrollbar(summary, orient='vertical', command=summary_text.yview)
    summary_text.configure(yscrollcommand=summary_scrollbar.set)
    summary_text.grid(row=0, column=0, sticky='nsew')
    summary_scrollbar.grid(row=0, column=1, sticky='ns')

    def refresh_summary_text(*_args):
        first, _last = summary_text.yview()
        summary_text.configure(state='normal')
        summary_text.replace('1.0', 'end-1c', self.shop_summary_var.get())
        summary_text.configure(state='disabled')
        summary_text.yview_moveto(first)

    self.shop_summary_var.trace_add('write', refresh_summary_text)
    refresh_summary_text()

    history = ttk.Frame(panels, padding=8)
    self.shop_history_panel = history
    panels.add(history, text='Run History')
    history.columnconfigure(0, weight=1)
    history.rowconfigure(0, weight=1)
    history_frame = ttk.Frame(history)
    history_frame.grid(row=0, column=0, sticky='nsew')
    self.shop_history_tree = _tree(
        history_frame,
        ('stage', 'mission'),
        (('stage', 'Stage', 80), ('mission', 'Completed Mission', 500)),
    )

    self.shop_search_var.trace_add(
        'write', lambda *_args: self.schedule_shop_search_refresh('catalogue')
    )
    self.shop_loadout_search_var.trace_add(
        'write', lambda *_args: self.schedule_shop_search_refresh('loadout')
    )
    self.shop_setup_search_var.trace_add(
        'write', lambda *_args: self.schedule_shop_search_refresh('setup')
    )
    self.shop_permanent_search_var.trace_add(
        'write', lambda *_args: self.schedule_shop_search_refresh('permanent')
    )
    self.sync_shop_workspace()
    tab_labels = (
        (panels, run_shop, 'Current Run Shop', 'Shop'),
        (panels, loadout, 'Current Loadout', 'Loadout'),
        (panels, permanent, 'Permanent Unlocks', 'Unlocks'),
        (panels, summary, 'Run Summary', 'Summary'),
        (panels, history, 'Run History', 'History'),
        (permanent_tabs, permanent_buffs, 'Permanent Unit Buffs', 'Unit Buffs'),
        (permanent_tabs, permanent_power_buffs, 'Permanent Power Buffs', 'Power Buffs'),
    )
    compact_layout = None
    stacked_actions = None

    def layout(width):
        nonlocal compact_layout, stacked_actions
        self.layout_shop_content(width)
        logical_width = width / (self.winfo_fpixels('1i') / 96)
        compact = logical_width < 670
        if compact != compact_layout:
            compact_layout = compact
            for notebook, page, full, short in tab_labels:
                notebook.tab(page, text=short if compact else full)
            filters.columnconfigure(0, weight=int(compact))
            filters.columnconfigure(1, weight=int(not compact))
            if compact:
                query.grid_configure(row=2, column=0, columnspan=2, padx=0)
            else:
                query.grid_configure(row=0, column=1, columnspan=1, padx=(8, 0))

        stack = logical_width < 520
        if stack != stacked_actions:
            stacked_actions = stack
            self.shop_stock_lock_button.grid_configure(
                columnspan=3 if stack else 1, sticky='e' if stack else '',
                padx=0 if stack else (0, 8), pady=(0, 4) if stack else 0,
            )
            self.shop_purchase_button.grid_configure(row=2 if stack else 1)
            self.shop_purchase_max_button.grid_configure(row=2 if stack else 1)

    viewport.layout = layout
    viewport.bind_controls()
