"""Private weapon/warhead spawning rules for on-kill rewards."""

from randomizer.rewards.on_kill import (
    ON_KILL_BUFF_TYPES, ON_KILL_VARIANTS, on_kill_spawn_unit,
)
from .base import (
    _collision_safe_type_id, _is_direct_weapon_reference_key,
    _remove_case_insensitive, _value_case_insensitive, parse_float,
)
from .clone_references import _standalone_clone_values_from_maps
from .ini import all_section_value_maps_preserve


ANIMATION_REGISTRY = 'MOROnKillAnimations'


def validate_on_kill_engine():
    """Check that the installed Ares exposes the mutation and owner flags."""
    from randomizer.core.paths import GAME_ROOT

    dll = GAME_ROOT / 'Ares.dll'
    try:
        data = dll.read_bytes()
    except OSError as exc:
        raise ValueError(f'Cannot verify on-kill support in {dll}') from exc
    required = ('InfDeathAnim', 'MakeInfantryOwner', 'AffectsOwner', 'AffectsEnemies')
    if any(tag.encode('ascii') + b'\0' not in data for tag in required):
        raise ValueError('This Ares.dll does not expose the reviewed on-kill tags')


def _reference(value):
    return str(value or '').partition(';')[0].strip()


class OnKillRules:
    """Allocate a private spawn chain for each buff and infantry type."""

    def __init__(self, lines, installed, rules, reserved_ids, register, *,
                 owner_family='', scope=''):
        self.installed = {str(name).upper(): values for name, values in installed.items()}
        self.current = {str(name).upper(): values for name, values in all_section_value_maps_preserve(lines).items()}
        self.rules = rules
        self.reserved = reserved_ids
        self.register = register
        self.owner_family = str(owner_family or '').strip().lower()
        self.scope = str(scope or '').strip()
        self.chains = {}

    def _values(self, section):
        section = section.upper()
        return _standalone_clone_values_from_maps(
            self.installed.get(section, {}), self.current.get(section, {}),
        )

    def _id(self, buff_id, kind, identity):
        return _collision_safe_type_id(
            f'MORK{buff_id}{kind}{identity}',
            f'on-kill:{buff_id}:{kind}:{identity}', self.reserved,
        )

    def apply(self, unit_id, weapon_values, buff_types, identity, *, attacker_factions=()):
        """Attach a spawn chain to a caller-owned damaging weapon copy."""
        active_buffs = ON_KILL_BUFF_TYPES.intersection(buff_types)
        if not active_buffs:
            return None
        warhead_id = _reference(_value_case_insensitive(weapon_values, 'Warhead'))
        projectile = _reference(_value_case_insensitive(weapon_values, 'Projectile'))
        if (not projectile or not warhead_id
                or _reference(_value_case_insensitive(weapon_values, 'Spawner')).lower() in ('true', 'yes', '1')
                or parse_float(_reference(_value_case_insensitive(weapon_values, 'Damage')), 0) <= 0):
            return None
        warhead = self._values(warhead_id)
        if (not _reference(_value_case_insensitive(warhead, 'Verses'))
                or _reference(_value_case_insensitive(warhead, 'AffectsEnemies', 'yes')).lower() in ('no', 'false', '0')):
            return None
        if (_reference(_value_case_insensitive(warhead, 'InfDeathAnim')).lower() not in ('', 'none', '<none>')
                or _reference(_value_case_insensitive(warhead, 'InfDeath', '0')) in ('8', '9', '10')):
            return None
        for buff_id in sorted(active_buffs):
            variant = ON_KILL_VARIANTS[buff_id]
            if not variant['enabled']:
                continue
            source = (on_kill_spawn_unit(self.owner_family, attacker_factions, unit_id)
                      or variant['spawn_unit']).upper()
            if not self._values(source):
                continue
            chain = self._chain(buff_id, variant, source)
            if not chain:
                continue
            private_wh = self._id(buff_id, 'WH', identity)
            self.register('Warheads', private_wh)
            self._apply_warhead(warhead, chain, variant)
            self.rules[private_wh] = warhead
            _remove_case_insensitive(weapon_values, 'Warhead')
            weapon_values['Warhead'] = private_wh
            return buff_id
        return None

    def _spawn_clone(self, source, clones_by_source):
        clone = clones_by_source.get(source)
        if clone in self.rules:
            return clone
        clone = self._id('necromancy', 'U', f'{self.scope}|{source}')
        values = self._values(source)
        _remove_case_insensitive(values, 'TechLevel', 'AllowedToStartInMultiplayer')
        if not _value_case_insensitive(values, 'Image'):
            values['Image'] = source
        values.update({'TechLevel': '-1', 'AllowedToStartInMultiplayer': 'no'})
        self.register('InfantryTypes', clone)
        self.rules[clone] = values
        clones_by_source[source] = clone
        return clone

    def _mutation_types(self):
        general = _standalone_clone_values_from_maps(self._values('General'), self.rules.get('General', {}))
        return [part.strip() for part in _reference(
            _value_case_insensitive(general, 'AnimToInfantry')
        ).split(',') if part.strip()]

    def _chain(self, buff_id, variant, source):
        key = (buff_id, source)
        if key in self.chains:
            return self.chains[key]
        if not self._mutation_types():
            return None
        animation = self._id(buff_id, 'A', f'{self.scope}|{source}').upper()
        self.register('Animations', animation)
        self.rules.setdefault(ANIMATION_REGISTRY, {})[animation] = variant['spawn_art']
        self.chains[key] = animation
        return animation

    def finish(self, clones_by_source):
        """Resolve MakeInfantry after the batch has applied all infantry buffs."""
        if not self.chains:
            return
        clones_by_source = dict(clones_by_source)
        mutation_types = self._mutation_types()
        indices = {unit_id.upper(): index for index, unit_id in enumerate(mutation_types)}
        for (_, source), animation in self.chains.items():
            spawn = self._spawn_clone(source, clones_by_source)
            if spawn.upper() not in indices:
                indices[spawn.upper()] = len(mutation_types)
                mutation_types.append(spawn)
            self.rules[animation] = {
                'Image': self.rules[ANIMATION_REGISTRY][animation],
                'MakeInfantry': str(indices[spawn.upper()]),
                'MakeInfantryOwner': 'killer', 'SpawnUnit': spawn,
            }
        self.rules.setdefault('General', {})['AnimToInfantry'] = ','.join(mutation_types)

    @staticmethod
    def _apply_warhead(warhead, chain, variant):
        _remove_case_insensitive(warhead, 'InfDeathAnim', 'AffectsAllies', 'AffectsOwner')
        warhead.update({'InfDeathAnim': chain, 'AffectsAllies': 'no', 'AffectsOwner': 'no'})


def on_kill_art_aliases(map_sections, art_sections):
    """Resolve private Ares mutation art using the final map's infantry slots."""
    aliases = {}
    types = [_reference(part).upper() for part in map_sections.get('GENERAL', {}).get('animtoinfantry', '').split(',') if part.strip()]
    infantry = {value.upper() for value in map_sections.get('INFANTRYTYPES', {}).values()}
    for animation, source in map_sections.get(ANIMATION_REGISTRY.upper(), {}).items():
        animation, source = animation.upper(), source.upper()
        metadata = map_sections.get(animation, {})
        spawn = metadata.get('spawnunit', '').upper()
        try:
            index = int(metadata['makeinfantry'])
        except (KeyError, ValueError) as exc:
            raise ValueError(f'Invalid on-kill mutation index for {animation}') from exc
        if (not 0 <= index < len(types) or types[index] != spawn
                or spawn not in infantry or not map_sections.get(spawn)
                or source not in art_sections):
            raise ValueError(f'Incomplete on-kill mutation art for {animation}')
        original = art_sections[source]
        aliases[animation] = {
            **{key: value for key, value in original.items()
               if key.lower() not in {
                   'image', 'makeinfantry', 'makeinfantryowner', 'next', 'report',
               }},
            'Image': source, 'MakeInfantry': str(index), 'MakeInfantryOwner': 'killer',
            'Start': '0', 'End': '1', 'Rate': '900', 'LoopCount': '1',
        }
    return aliases


def on_kill_weapon_is_effective(sections, details):
    """Check that a private clone weapon reaches a registered mutation animation."""
    normalized = {name.upper(): values for name, values in sections.items()}
    animations = {name.upper() for name in normalized.get(ANIMATION_REGISTRY.upper(), {})}
    registered = {value.upper() for value in normalized.get('ANIMATIONS', {}).values()}
    warheads = {value.upper() for value in normalized.get('WARHEADS', {}).values()}
    clone = normalized.get(str(details.get('clone_id') or '').upper(), {})
    references = {
        _reference(value).upper() for key, value in clone.items()
        if _is_direct_weapon_reference_key(key)
    }
    for weapon in details.get('weapon_clone_ids', {}).values():
        if weapon.upper() not in references:
            continue
        wh = normalized.get(weapon.upper(), {}).get('warhead', '').upper()
        animation = normalized.get(wh, {}).get('infdeathanim', '').upper()
        if wh in warheads and animation in animations and animation in registered:
            return True
    return False
