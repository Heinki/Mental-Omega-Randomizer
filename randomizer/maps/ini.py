"""Small INI helpers used by map and launcher patching.

Mental Omega maps are INI-like but may contain repeated numeric lists and must
retain their original ordering. Distinct section names can differ only in
case, such as the YUNRU TechnoType and Yunru CountryType in Tainted Empire.
"""


class IniLines(list):
    """Mutable map lines with read indexes invalidated by every mutation."""

    def __init__(self, values=()):
        super().__init__(values)
        self._invalidate_indexes()

    def _invalidate_indexes(self):
        self._section_bounds_cache = None
        self._section_values_cache = {}
        self._section_values_preserve_cache = {}
        self._all_sections_cache = None
        self._all_sections_preserve_cache = None

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self._invalidate_indexes()

    def __delitem__(self, key):
        super().__delitem__(key)
        self._invalidate_indexes()

    def __iadd__(self, values):
        result = super().__iadd__(values)
        self._invalidate_indexes()
        return result

    def __imul__(self, count):
        result = super().__imul__(count)
        self._invalidate_indexes()
        return result

    def append(self, value):
        super().append(value)
        self._invalidate_indexes()

    def extend(self, values):
        super().extend(values)
        self._invalidate_indexes()

    def insert(self, index, value):
        super().insert(index, value)
        self._invalidate_indexes()

    def pop(self, index=-1):
        value = super().pop(index)
        self._invalidate_indexes()
        return value

    def remove(self, value):
        super().remove(value)
        self._invalidate_indexes()

    def clear(self):
        super().clear()
        self._invalidate_indexes()

    def reverse(self):
        super().reverse()
        self._invalidate_indexes()

    def sort(self, *args, **kwargs):
        super().sort(*args, **kwargs)
        self._invalidate_indexes()


def read_text(path):
    return path.read_text(encoding='utf-8', errors='ignore')


def set_ini_value_lines(text, section, key, value):
    lines = text.splitlines()
    output = []
    in_section = False
    section_found = False
    key_written = False
    for line in lines:
        stripped = line.split(';', 1)[0].strip()
        is_section = stripped.startswith('[') and stripped.endswith(']')
        if is_section:
            if in_section and not key_written:
                output.append(f'{key}={value}')
                key_written = True
            current = stripped[1:-1].strip()
            in_section = current.lower() == section.lower()
            section_found = section_found or in_section
        elif in_section and '=' in stripped:
            current_key = stripped.split('=', 1)[0].strip()
            if current_key.lower() == key.lower():
                output.append(f'{key}={value}')
                key_written = True
                continue
        output.append(line)
    if in_section and not key_written:
        output.append(f'{key}={value}')
    if not section_found:
        if output and output[-1].strip():
            output.append('')
        output.extend([f'[{section}]', f'{key}={value}'])
    return '\r\n'.join(output) + '\r\n'


def find_section_bounds(lines, section):
    wanted = section.lower()
    if isinstance(lines, IniLines):
        if lines._section_bounds_cache is None:
            # Support placement reads many generated type sections, including
            # absent types. Index all bounds once per map revision instead of
            # scanning the entire enlarged map for every individual lookup.
            exact_bounds = {}
            folded_bounds = {}
            current = None
            start = None
            for index, line in enumerate(lines):
                stripped = line.split(';', 1)[0].strip()
                if stripped.startswith('[') and stripped.endswith(']'):
                    if current is not None:
                        exact_bounds.setdefault(current, (start, index))
                        folded_bounds.setdefault(current.lower(), (start, index))
                    current = stripped[1:-1].strip()
                    start = index
            if current is not None:
                exact_bounds.setdefault(current, (start, len(lines)))
                folded_bounds.setdefault(current.lower(), (start, len(lines)))
            lines._section_bounds_cache = (exact_bounds, folded_bounds)
        exact_bounds, folded_bounds = lines._section_bounds_cache
        return exact_bounds.get(section, folded_bounds.get(wanted, (None, None)))
    start = None
    fallback = (None, None)
    exact = False
    for index, line in enumerate(lines):
        stripped = line.split(';', 1)[0].strip()
        if stripped.startswith('[') and stripped.endswith(']'):
            if start is not None:
                if exact:
                    return start, index
                if fallback[0] is None:
                    fallback = (start, index)
                start = None
            name = stripped[1:-1].strip()
            if name.lower() == wanted:
                start = index
                exact = name == section
    if start is not None and (exact or fallback[0] is None):
        return start, len(lines)
    return fallback


def section_lines(lines, section):
    start, end = find_section_bounds(lines, section)
    return [] if start is None else lines[start + 1:end]


def section_value_map(lines, section):
    cache_key = section
    if isinstance(lines, IniLines):
        cached = lines._section_values_cache.get(cache_key)
        if cached is not None:
            return dict(cached)
    values = {}
    for line in section_lines(lines, section):
        if not line.lstrip().startswith(';') and '=' in line:
            key, value = line.split('=', 1)
            values[key.strip().lower()] = value.strip()
    if isinstance(lines, IniLines):
        lines._section_values_cache[cache_key] = dict(values)
    return values


def section_value_map_preserve(lines, section):
    cache_key = section
    if isinstance(lines, IniLines):
        cached = lines._section_values_preserve_cache.get(cache_key)
        if cached is not None:
            return dict(cached)
    values = {}
    for line in section_lines(lines, section):
        if not line.lstrip().startswith(';') and '=' in line:
            key, value = line.split('=', 1)
            values[key.strip()] = value.strip()
    if isinstance(lines, IniLines):
        lines._section_values_preserve_cache[cache_key] = dict(values)
    return values


def all_section_value_maps(lines):
    if isinstance(lines, IniLines) and lines._all_sections_cache is not None:
        return {
            section: dict(values)
            for section, values in lines._all_sections_cache.items()
        }
    sections = {}
    current_values = None
    for line in lines:
        stripped = line.split(';', 1)[0].strip()
        if stripped.startswith('[') and stripped.endswith(']'):
            current_values = {}
            sections[stripped[1:-1].strip()] = current_values
        elif current_values is not None and '=' in stripped:
            key, value = line.split('=', 1)
            current_values[key.strip().lower()] = value.strip()
    if isinstance(lines, IniLines):
        lines._all_sections_cache = {
            section: dict(values) for section, values in sections.items()
        }
    return sections


def all_section_value_maps_preserve(lines):
    """Read native section headers, including trailing comments, preserving keys."""
    if (
        isinstance(lines, IniLines)
        and lines._all_sections_preserve_cache is not None
    ):
        return {
            section: dict(values)
            for section, values in lines._all_sections_preserve_cache.items()
        }
    sections = {}
    current_values = None
    for line in lines:
        stripped = line.split(';', 1)[0].strip()
        if stripped.startswith('[') and stripped.endswith(']'):
            current_values = {}
            sections[stripped[1:-1].strip()] = current_values
        elif current_values is not None and '=' in stripped:
            key, value = line.split('=', 1)
            current_values[key.strip()] = value.strip()
    if isinstance(lines, IniLines):
        lines._all_sections_preserve_cache = {
            section: dict(values) for section, values in sections.items()
        }
    return sections


def next_numeric_section_index(lines, section):
    highest = -1
    for line in section_lines(lines, section):
        if '=' in line:
            key = line.split('=', 1)[0].strip()
            if key.isdigit():
                highest = max(highest, int(key))
    return highest + 1


def append_section_list_entry(lines, section, value):
    start, end = find_section_bounds(lines, section)
    if start is None:
        if lines and lines[-1].strip():
            lines.append('')
        lines.extend([f'[{section}]', f'0={value}'])
        return
    lines.insert(end, f'{next_numeric_section_index(lines, section)}={value}')


def append_section_entry(lines, section, key, value):
    start, end = find_section_bounds(lines, section)
    if start is None:
        if lines and lines[-1].strip():
            lines.append('')
        lines.extend([f'[{section}]', f'{key}={value}'])
        return
    lines.insert(end, f'{key}={value}')


def parse_action_groups(value):
    tokens = [token.strip() for token in value.split(',')]
    if not tokens:
        return (0, [])
    try:
        count = int(tokens[0])
    except ValueError:
        return (0, [])
    groups = []
    cursor = 1
    while cursor + 7 < len(tokens):
        groups.append(tokens[cursor:cursor + 8])
        cursor += 8
    return (count, groups)


def action_group_tokens(groups):
    return [token for group in groups for token in group]


def merge_ini_section_values(lines, section_values):
    """Merge many sections in one pass instead of rescanning per key."""
    if not any(section_values.values()):
        return
    # Match exact authored headers first. Country and unit IDs can differ
    # only in case. Keep the existing case-insensitive fallback for callers
    # that use a different spelling of an otherwise unambiguous section.
    names = set()
    first_by_lower = {}
    for line in lines:
        if not line.lstrip().startswith('['):
            continue
        stripped = line.split(';', 1)[0].strip()
        if stripped.endswith(']'):
            name = stripped[1:-1].strip()
            names.add(name)
            first_by_lower.setdefault(name.lower(), name)
    pending = {}
    for section, values in section_values.items():
        if values:
            name = section if section in names else first_by_lower.setdefault(
                section.lower(), section,
            )
            pending.setdefault(name, {}).update({
                key.lower(): (key, value) for key, value in values.items()
            })

    output = []
    active_values = None
    seen_keys = set()
    found_sections = set()

    def flush_missing_values():
        if active_values is not None:
            for key_lower in sorted(active_values, key=lambda item: active_values[item][0]):
                if key_lower not in seen_keys:
                    key, value = active_values[key_lower]
                    if value is not None:
                        output.append(f'{key}={value}')

    for line in lines:
        stripped = line.split(';', 1)[0].strip()
        if stripped.startswith('[') and stripped.endswith(']'):
            flush_missing_values()
            section_key = stripped[1:-1].strip()
            active_key = section_key if section_key in pending and section_key not in found_sections else None
            if active_key is not None:
                found_sections.add(active_key)
                active_values = pending[active_key]
                seen_keys = set()
            else:
                active_values = None
                seen_keys = set()
            output.append(line)
            continue
        if active_values is not None and '=' in stripped:
            key_lower = line.split('=', 1)[0].strip().lower()
            replacement = active_values.get(key_lower)
            if replacement is not None:
                key, value = replacement
                if value is not None:
                    output.append(f'{key}={value}')
                seen_keys.add(key_lower)
                continue
        output.append(line)

    flush_missing_values()
    for section, values in pending.items():
        if section in found_sections:
            continue
        if output and output[-1].strip():
            output.append('')
        output.append(f'[{section}]')
        for _, (key, value) in sorted(values.items(), key=lambda item: item[1][0]):
            if value is not None:
                output.append(f'{key}={value}')
    lines[:] = output
