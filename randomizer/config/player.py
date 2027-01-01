"""Read and persist launcher/player options in a small YAML subset."""

from randomizer.core.paths import CONFIG_DIR, LEGACY_CONFIG_DIR
from randomizer.core.storage import atomic_write_text
from randomizer.config.static import static_config_section


CONFIG_PATH = CONFIG_DIR / 'mental_omega_randomizer.yaml'
LEGACY_CONFIG_PATH = LEGACY_CONFIG_DIR / CONFIG_PATH.name

DEFAULT_CONFIG = static_config_section(
    'default_player_config.json', 'defaults', dict
)
UNIT_BUFF_CATALOGUE_VERSION = 9
UNIT_BUFF_TYPES_INTRODUCED = {
    1: ('passenger_capacity', 'open_topped'),
    2: ('storage', 'income'),
    3: ('mind_control',),
    4: ('initial_passenger',),
    5: ('self_healing_cap', 'self_healing_rate'),
    6: ('psychic_resistance',),
    7: ('emp_shielding', 'unstoppable_infantry', 'toxic_adaptation'),
    8: ('suppressive_fire', 'armor_shredder', 'emp_ammunition',
        'cryogenic_ammunition', 'cryogenic_ammunition_upgrade'),
    9: ('necromancy',),
}
POWER_BUFF_CATALOGUE_VERSION = 1
POWER_BUFF_TYPES_INTRODUCED = {
    1: ('vision',),
}
ENEMY_STACK_MODEL_VERSION = 6
ENEMY_POWER_IDS_INTRODUCED = {
    5: (
        'ai_lightning_storm',
        'ai_nuclear_missile',
        'ai_psychic_dominator',
        'ai_great_tempest',
    ),
    6: (
        'ai_bloodhounds',
        'ai_moon_reinforcements',
    ),
}


def deep_copy(value):
    if isinstance(value, dict):
        return {key: deep_copy(item) for key, item in value.items()}
    if isinstance(value, list):
        return [deep_copy(item) for item in value]
    return value


def deep_merge(defaults, loaded):
    merged = deep_copy(defaults)
    for key, value in (loaded or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


MISSION_EXCLUSION_KEYS = (
    'excluded_mission_codes',
    'excluded_coop_mission_codes',
    'excluded_challenge_mission_codes',
)


def normalize_mission_exclusions(generation):
    """Normalize mission codes in shared settings and server seeds."""
    if not isinstance(generation, dict):
        raise ValueError('Generation settings must be an object.')
    keys = MISSION_EXCLUSION_KEYS
    if 'included_mission_codes' in generation:
        keys = (*keys, 'included_mission_codes')
    for key in keys:
        values = generation.get(key, [])
        if not isinstance(values, list) or any(not isinstance(code, str) for code in values):
            raise ValueError(f'{key} must be a list of mission codes.')
        generation[key] = sorted({code.strip().upper() for code in values if code.strip()})


def migrate_loaded_config(loaded):
    """Enable newly introduced buff types once without restoring old toggles."""
    if not isinstance(loaded, dict):
        return False
    changed = False
    if loaded.get('mission_category') not in {'campaign', 'coop', 'challenge'}:
        loaded['mission_category'] = 'coop' if loaded.get('coop_mode') else 'campaign'
        changed = True
    count = loaded.get('challenge_player_count', 1)
    if type(count) is not int or count not in (1, 2):
        loaded['challenge_player_count'] = 1
        changed = True
    if type(loaded.get('challenge_ai_enabled', False)) is not bool:
        loaded['challenge_ai_enabled'] = False
        changed = True
    for key, fallback in (('challenge_solo_color', 'Teal'),
                          ('challenge_ai_country', 'USSR'),
                          ('challenge_ai_color', 'Red')):
        if key in loaded and (not isinstance(loaded[key], str) or not loaded[key].strip()):
            loaded[key] = DEFAULT_CONFIG.get(key, fallback)
            changed = True
    if loaded.get('challenge_ai_difficulty', 'Normal') not in ('Easy', 'Normal', 'Hard'):
        loaded['challenge_ai_difficulty'] = 'Normal'
        changed = True
    if 'coop_feature_enabled' in loaded:
        loaded.pop('coop_feature_enabled')
        changed = True
    if loaded.get('coop_network_mode') != 'zerotier':
        loaded['coop_network_mode'] = 'zerotier'
        changed = True
    archipelago = loaded.get('archipelago')
    if isinstance(archipelago, dict):
        server = str(archipelago.get('server') or '').strip()
        if server.casefold() in {
            '',
            'archipelaog.gg',
            'ws://archipelaog.gg',
            'wss://archipelaog.gg',
            'ws://archipelago.gg',
            'wss://archipelago.gg',
        }:
            archipelago['server'] = 'archipelago.gg'
            changed = True
    generation = loaded.get('generation')
    if not isinstance(generation, dict):
        return changed
    if generation.get('reward_mode') == 'Chaos (Experimental)':
        generation['reward_mode'] = 'Chaos'
        changed = True
    try:
        version = max(0, int(generation.get('unit_buff_catalogue_version', 0)))
    except (TypeError, ValueError):
        version = 0
    enabled = generation.get('enabled_buff_types')
    if isinstance(enabled, list):
        for introduced_version in range(
            version + 1,
            UNIT_BUFF_CATALOGUE_VERSION + 1,
        ):
            for buff_type in UNIT_BUFF_TYPES_INTRODUCED.get(
                introduced_version, ()
            ):
                if buff_type not in enabled:
                    enabled.append(buff_type)
                    changed = True
    if version < UNIT_BUFF_CATALOGUE_VERSION:
        generation['unit_buff_catalogue_version'] = (
            UNIT_BUFF_CATALOGUE_VERSION
        )
        changed = True
    try:
        power_version = max(
            0, int(generation.get('power_buff_catalogue_version', 0))
        )
    except (TypeError, ValueError):
        power_version = 0
    enabled_power = generation.get('enabled_power_buff_types')
    if isinstance(enabled_power, list):
        for introduced_version in range(
            power_version + 1,
            POWER_BUFF_CATALOGUE_VERSION + 1,
        ):
            for buff_type in POWER_BUFF_TYPES_INTRODUCED.get(
                introduced_version, ()
            ):
                if buff_type not in enabled_power:
                    enabled_power.append(buff_type)
                    changed = True
    if power_version < POWER_BUFF_CATALOGUE_VERSION:
        generation['power_buff_catalogue_version'] = (
            POWER_BUFF_CATALOGUE_VERSION
        )
        changed = True
    enemy_scaling = generation.get('enemy_scaling')
    if isinstance(enemy_scaling, dict):
        try:
            enemy_version = max(
                0, int(enemy_scaling.get('stack_model_version', 1))
            )
        except (TypeError, ValueError):
            enemy_version = 1
        if enemy_version < ENEMY_STACK_MODEL_VERSION:
            caps = enemy_scaling.get('caps')
            if enemy_version < 2 and isinstance(caps, dict):
                for effect_id, cap in tuple(caps.items()):
                    if cap == 3:
                        caps[effect_id] = 5
                        changed = True
            allowed = enemy_scaling.get('allowed_buff_ids')
            if isinstance(allowed, list) and '*' not in allowed:
                for introduced_version in range(
                    enemy_version + 1,
                    ENEMY_STACK_MODEL_VERSION + 1,
                ):
                    for effect_id in ENEMY_POWER_IDS_INTRODUCED.get(
                        introduced_version, ()
                    ):
                        if effect_id not in allowed:
                            allowed.append(effect_id)
                            changed = True
            enemy_scaling['stack_model_version'] = (
                ENEMY_STACK_MODEL_VERSION
            )
            changed = True
    return changed


def parse_scalar(value):
    value = value.strip()
    if not value:
        return ''
    if value in ("''", '""'):
        return ''
    if value.startswith("'") and value.endswith("'"):
        return value[1:-1].replace("''", "'")
    if value.startswith('"') and value.endswith('"'):
        return value[1:-1].replace('\\"', '"')
    if value.startswith('[') and value.endswith(']'):
        inner = value[1:-1].strip()
        if not inner:
            return []
        return [parse_scalar(part.strip()) for part in inner.split(',')]
    if value == '{}':
        return {}
    lowered = value.lower()
    if lowered == 'true':
        return True
    if lowered == 'false':
        return False
    try:
        return int(value)
    except ValueError:
        return value


def quote_yaml_string(value):
    if value == '':
        return "''"
    needs_quote = (
        value.strip() != value
        or value.lower() in {'true', 'false', 'null'}
        or value.startswith(('-', '[', '{', '#', '!', '&', '*'))
        or any(char in value for char in [':', '#', "'", '"'])
    )
    if not needs_quote:
        try:
            int(value)
        except ValueError:
            return value
    return "'" + value.replace("'", "''") + "'"


def scalar_to_yaml(value):
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, int):
        return str(value)
    if isinstance(value, list):
        return '[' + ', '.join(scalar_to_yaml(item) for item in value) + ']'
    return quote_yaml_string(str(value))


def parse_simple_yaml_text(text):
    """Parse the launcher's deliberately small mapping/scalar YAML subset."""
    root = {}
    stack = [(-1, root)]
    for raw_line in str(text).splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith('#'):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(' '))
        line = raw_line.strip()
        if ':' not in line:
            continue
        key, value = line.split(':', 1)
        key = key.strip()
        value = value.strip()
        while stack and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if value == '':
            child = {}
            parent[key] = child
            stack.append((indent, child))
        else:
            parent[key] = parse_scalar(value)
    return root


def read_simple_yaml(path):
    if not path.exists():
        return {}
    return parse_simple_yaml_text(
        path.read_text(encoding='utf-8', errors='ignore')
    )


def simple_yaml_mapping_lines(data, indent=0):
    """Serialize a nested mapping using the same readable config format."""
    lines = []

    def append_mapping(mapping, current_indent):
        prefix = ' ' * current_indent
        for key, value in mapping.items():
            if isinstance(value, dict):
                if value:
                    lines.append(f'{prefix}{key}:')
                    append_mapping(value, current_indent + 2)
                else:
                    lines.append(f'{prefix}{key}: {{}}')
            else:
                lines.append(f'{prefix}{key}: {scalar_to_yaml(value)}')

    append_mapping(data, indent)
    return lines


def write_simple_yaml(path, data):
    lines = [
        '# Mental Omega Randomizer player config.',
        '# Shared by standalone and Archipelago launcher workflows.',
        '# Archipelago player YAML is exported from the launcher AP tab.',
        '',
    ]

    lines.extend(simple_yaml_mapping_lines(data))
    atomic_write_text(path, '\n'.join(lines) + '\n')


def load_config():
    migrate_legacy_config()
    loaded = read_simple_yaml(CONFIG_PATH)
    migrated = migrate_loaded_config(loaded)
    config = deep_merge(DEFAULT_CONFIG, loaded)
    if migrated or not CONFIG_PATH.exists():
        save_config(config)
    return config


def save_config(config):
    cleaned = deep_merge(DEFAULT_CONFIG, config)
    cleaned.pop('coop_feature_enabled', None)
    write_simple_yaml(CONFIG_PATH, cleaned)


def migrate_legacy_config():
    """Move pre-package player YAML into its grouped configuration folder."""
    if CONFIG_PATH.exists() or not LEGACY_CONFIG_PATH.is_file():
        return
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    LEGACY_CONFIG_PATH.replace(CONFIG_PATH)
