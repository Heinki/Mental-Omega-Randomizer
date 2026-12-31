"""Private weapon/warhead spawning rules for reviewed on-kill rewards."""

from randomizer.rewards.on_kill import (
    ON_KILL_BUFF_TYPES, on_kill_spawn_unit, on_kill_variant,
)
from .base import _collision_safe_type_id, _remove_case_insensitive, _value_case_insensitive, parse_float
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
    """Allocate one spawn chain per variant in a player-clone batch."""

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

    def _id(self, buff_id, kind, identity=''):
        return _collision_safe_type_id(
            f'MORK{buff_id}{kind}{identity}',
            f'on-kill:{buff_id}:{kind}:{identity}', self.reserved,
        )

    def apply(self, unit_id, original_weapon, weapon_values, buff_types, identity):
        """Modify only a caller-owned weapon copy, returning the applied buff ID."""
        for buff_id in sorted(ON_KILL_BUFF_TYPES.intersection(buff_types)):
            variant = on_kill_variant(buff_id, unit_id)
            if not variant:
                continue
            expected = variant['attackers'][unit_id.upper()].get(original_weapon.upper())
            warhead_id = _reference(_value_case_insensitive(weapon_values, 'Warhead'))
            native_weapon = self.installed.get(original_weapon.upper(), {})
            native_projectile = _reference(_value_case_insensitive(native_weapon, 'Projectile'))
            projectile = _reference(_value_case_insensitive(weapon_values, 'Projectile'))
            if (not expected or warhead_id.upper() != expected
                    or not native_projectile or projectile.upper() != native_projectile.upper()
                    or any(_reference(_value_case_insensitive(weapon_values, flag)).lower() in ('true', 'yes', '1')
                           for flag in ('Spawner', 'Suicide', 'AreaFire', 'UseFireParticles', 'UseSparkParticles'))
                    or parse_float(_reference(_value_case_insensitive(weapon_values, 'RadLevel')), 0) > 0
                    or parse_float(_reference(_value_case_insensitive(weapon_values, 'Damage')), 0) <= 0):
                continue
            warhead = self._values(warhead_id)
            if (not _reference(_value_case_insensitive(warhead, 'Verses'))
                    or _reference(_value_case_insensitive(warhead, 'AffectsEnemies', 'yes')).lower() in ('no', 'false', '0')
                    or parse_float(_reference(_value_case_insensitive(warhead, 'CellSpread')), 0) > 0
                    or _reference(_value_case_insensitive(warhead, 'InfDeathAnim')).lower() not in ('', 'none', '<none>')
                    or _reference(_value_case_insensitive(warhead, 'InfDeath', '0')) in ('8', '9', '10')
                    or any(_reference(_value_case_insensitive(warhead, key)).lower() not in ('', 'none', '<none>')
                           for key in ('KillWeapon', 'KillWeapon.OnFirer'))):
                continue
            chain = self._chain(buff_id, variant, unit_id)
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

    def _spawn_unit(self, buff_id, variant, attacker_id):
        # A reviewed attacker with an explicit faction mapping uses that
        # installed native infantry. The legacy spawn_unit remains the
        # fallback for reviewed attackers without a specific mapping.
        source = (on_kill_spawn_unit(self.owner_family, attacker_id)
                  or variant['spawn_unit']).upper()
        native = self.installed.get(source, {})
        registered = {_reference(value).upper() for value in self.installed.get('INFANTRYTYPES', {}).values()}
        if source not in registered or not native:
            return None
        if not variant['spawn_overrides']:
            return source
        spawn_id = self._id(buff_id, 'U')
        values = _standalone_clone_values_from_maps(native, variant['spawn_overrides'])
        _remove_case_insensitive(values, 'TechLevel', 'AllowedToStartInMultiplayer')
        if not _value_case_insensitive(values, 'Image'):
            values['Image'] = source
        values.update({'TechLevel': '-1', 'AllowedToStartInMultiplayer': 'no'})
        self.register('InfantryTypes', spawn_id)
        self.rules[spawn_id] = values
        return spawn_id

    def _chain(self, buff_id, variant, attacker_id):
        attacker_id = attacker_id.upper()
        chain_key = (buff_id, attacker_id)
        if chain_key in self.chains:
            return self.chains[chain_key]
        general = _standalone_clone_values_from_maps(self._values('General'), self.rules.get('General', {}))
        mutation_types = [part.strip() for part in _reference(
            _value_case_insensitive(general, 'AnimToInfantry')
        ).split(',') if part.strip()]
        if not mutation_types:
            return None
        spawn = self._spawn_unit(buff_id, variant, attacker_id)
        if not spawn:
            return None
        identity = f'{self.scope}{self.owner_family}{attacker_id}{spawn}'
        animation = self._id(buff_id, 'A', identity).upper()
        self.register('Animations', animation)
        if spawn.upper() not in {entry.upper() for entry in mutation_types}:
            mutation_types.append(spawn)
        index = next(i for i, entry in enumerate(mutation_types) if entry.upper() == spawn.upper())
        self.rules.setdefault('General', {})['AnimToInfantry'] = ','.join(mutation_types)
        self.rules[animation] = {
            'Image': variant['spawn_art'], 'MakeInfantry': str(index),
            'MakeInfantryOwner': 'killer', 'SpawnUnit': spawn,
        }
        self.rules.setdefault(ANIMATION_REGISTRY, {})[animation] = variant['spawn_art']
        self.chains[chain_key] = animation
        return animation

    @staticmethod
    def _apply_warhead(warhead, chain, variant):
        _remove_case_insensitive(warhead, 'InfDeathAnim', 'AffectsAllies', 'AffectsOwner')
        warhead.update({'InfDeathAnim': chain, 'AffectsAllies': 'no', 'AffectsOwner': 'no'})


def on_kill_art_aliases(map_sections, art_sections):
    """Resolve private Ares mutation art using the final map's infantry slots."""
    aliases = {}
    types = [_reference(part).upper() for part in map_sections.get('GENERAL', {}).get('animtoinfantry', '').split(',') if part.strip()]
    for animation, source in map_sections.get(ANIMATION_REGISTRY.upper(), {}).items():
        animation, source = animation.upper(), source.upper()
        metadata = map_sections.get(animation, {})
        spawn = metadata.get('spawnunit', '').upper()
        try:
            index = int(metadata['makeinfantry'])
        except (KeyError, ValueError) as exc:
            raise ValueError(f'Invalid on-kill mutation index for {animation}') from exc
        if not 0 <= index < len(types) or types[index] != spawn or source not in art_sections:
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
        if key in {'primary', 'secondary', 'eliteprimary', 'elitesecondary'}
    }
    for weapon in details.get('weapon_clone_ids', {}).values():
        if weapon.upper() not in references:
            continue
        wh = normalized.get(weapon.upper(), {}).get('warhead', '').upper()
        animation = normalized.get(wh, {}).get('infdeathanim', '').upper()
        if wh in warheads and animation in animations and animation in registered:
            return True
    return False
