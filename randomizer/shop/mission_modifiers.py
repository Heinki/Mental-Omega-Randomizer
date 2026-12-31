"""Deterministic one-mission boons and high-risk challenge effects."""

from collections import Counter
from dataclasses import dataclass, replace
from hashlib import sha256

from randomizer.config.static import load_static_config
from randomizer.config.tuning import BUFF_EFFECTS, stacking_stack_limit
from randomizer.rewards.catalogue import REWARD_POOL, buff_stack_limit
from randomizer.missions.overrides import MISSIONS_WITH_ENEMY_SCALING_DISABLED

from .active import active_shop_reward_ids
from .catalogue import canonical_reward_for_id
from .text import gem_text
from .model import MissionEconomyClass
from .modifiers import modifier_effects


@dataclass(frozen=True)
class ShopMissionModifier:
    id: str
    title: str
    description: str
    bonus_run_coins: int
    bonus_meta_coins: int
    player_reward_ids: tuple[str, ...] = ()
    enemy_reward_id: str = ''
    buffs_allied_helpers: bool = False
    exclusive_reward_ids: tuple[str, ...] = ()
    extra_challenge: 'ShopMissionModifier | None' = None

    @property
    def challenge(self):
        return bool(self.enemy_reward_id or self.extra_challenge)

    @property
    def reward_text(self):
        return (
            f'+{self.bonus_run_coins} Ore / '
            f'+{gem_text(self.bonus_meta_coins)}'
        )


_MISSION_EFFECT_CONFIG = load_static_config('shop_mode.json')['mission_effects']
MISSION_MODIFIERS = tuple(
    ShopMissionModifier(
        id=effect_id,
        title=str(definition['title']),
        description=str(definition['description']),
        bonus_run_coins=int(definition['bonus_run_coins']),
        bonus_meta_coins=int(definition['bonus_meta_coins']),
        player_reward_ids=tuple(definition.get('player_reward_ids', ())),
        enemy_reward_id=str(definition.get('enemy_reward_id', '')),
        buffs_allied_helpers=bool(
            definition.get('buffs_allied_helpers', False)
        ),
        exclusive_reward_ids=tuple(
            definition.get('exclusive_reward_ids', ())
        ),
    )
    for effect_id, definition in _MISSION_EFFECT_CONFIG.items()
)
CHALLENGE_MODIFIERS = tuple(
    modifier for modifier in MISSION_MODIFIERS if modifier.challenge
)
PLAYER_BOON_MODIFIERS = tuple(
    modifier for modifier in MISSION_MODIFIERS if not modifier.challenge
)


def _eligible_player_boons(owned_reward_ids=()):
    owned = {str(reward_id) for reward_id in owned_reward_ids}
    eligible = tuple(
        modifier for modifier in PLAYER_BOON_MODIFIERS
        if not owned.intersection(modifier.exclusive_reward_ids)
    )
    return eligible or tuple(
        modifier for modifier in PLAYER_BOON_MODIFIERS
        if not modifier.exclusive_reward_ids
    )


def mission_modifier_for_offer(run_seed, stage, offer, *, owned_reward_ids=()):
    """Return stable modifier using player-first early-run difficulty pacing."""
    if offer is None or offer.economy_class not in {
        MissionEconomyClass.ACT_1,
        MissionEconomyClass.ACT_2,
    }:
        return None
    stream = (
        f'shop_mission_modifier\0{run_seed}\0{int(stage)}\0'
        f'{offer.mission_code}'
    ).encode('utf-8')
    digest = sha256(stream).digest()
    stage = int(stage)
    if stage <= 2:
        appearance_percent = 60
        challenge_percent = 5
    elif stage <= 5:
        appearance_percent = 50
        challenge_percent = 20
    else:
        appearance_percent = 65
        challenge_percent = 70
    if int.from_bytes(digest[:2], 'big') % 100 >= appearance_percent:
        return None
    pool = CHALLENGE_MODIFIERS
    if int.from_bytes(digest[2:4], 'big') % 100 >= challenge_percent:
        pool = _eligible_player_boons(owned_reward_ids)
    return pool[
        int.from_bytes(digest[4:6], 'big') % len(pool)
    ]


def _raw_run_offer_modifier(
    run, offer, offer_index, *, challenge_slots, owned_reward_ids
):
    if modifier_effects(run.modifiers)['force_enemy_challenge']:
        stream = (
            f'shop_hardcore_challenge\0{run.seed}\0{run.stage}\0'
            f'{offer_index}\0{offer.mission_code}'
        ).encode('utf-8')
        digest = sha256(stream).digest()
        return CHALLENGE_MODIFIERS[
            int.from_bytes(digest[:2], 'big') % len(CHALLENGE_MODIFIERS)
        ]
    if 0 <= offer_index < max(0, int(challenge_slots)):
        stream = (
            f'shop_permanent_challenge\0{run.seed}\0{run.stage}\0'
            f'{offer_index}\0{offer.mission_code}'
        ).encode('utf-8')
        digest = sha256(stream).digest()
        pool = CHALLENGE_MODIFIERS
        if int(run.stage) <= 5:
            pool = _eligible_player_boons(owned_reward_ids)
        return pool[
            int.from_bytes(digest[:2], 'big') % len(pool)
        ]
    return mission_modifier_for_offer(
        run.seed,
        run.stage,
        offer,
        owned_reward_ids=owned_reward_ids,
    )


def _unused_modifier(raw_modifier, used_ids, owned_reward_ids):
    if raw_modifier is None or raw_modifier.id not in used_ids:
        return raw_modifier
    pool = (
        CHALLENGE_MODIFIERS
        if raw_modifier.challenge else _eligible_player_boons(owned_reward_ids)
    )
    start = pool.index(raw_modifier)
    return next(
        (
            pool[(start + offset) % len(pool)]
            for offset in range(1, len(pool))
            if pool[(start + offset) % len(pool)].id not in used_ids
        ),
        raw_modifier,
    )


def _with_black_market_challenge(modifier, challenge):
    if challenge is None:
        return modifier
    label = f'Black Market: {challenge.title}'
    if modifier is None:
        return ShopMissionModifier(
            id='', title=label, description=challenge.description,
            bonus_run_coins=challenge.bonus_run_coins,
            bonus_meta_coins=challenge.bonus_meta_coins,
            extra_challenge=challenge,
        )
    return replace(
        modifier,
        title=f'{modifier.title} + {label}',
        description=f'{modifier.description} {challenge.description}',
        bonus_run_coins=modifier.bonus_run_coins + challenge.bonus_run_coins,
        bonus_meta_coins=modifier.bonus_meta_coins + challenge.bonus_meta_coins,
        extra_challenge=challenge,
    )


def _black_market_challenge(run, offer, original, mission):
    if (
        run.selected_mission_code != offer.mission_code
        or not modifier_effects(run.modifiers)['black_market_challenge']
    ):
        return None
    mission = mission or {}
    if shop_enemy_buff_block_reason(mission, offer.mission_code):
        return None
    already_used = original.enemy_reward_id if original else ''
    choices = []
    for challenge in CHALLENGE_MODIFIERS:
        if challenge.enemy_reward_id == already_used:
            continue
        reward = canonical_reward_for_id(challenge.enemy_reward_id)
        if not reward.get('enemy_reward') or not _shop_enemy_maximum(run, reward):
            continue
        choices.append(challenge)
    if not choices:
        return None
    stream = f'black_market:{run.seed}:{run.stage}:{offer.mission_code}'
    index = int.from_bytes(sha256(stream.encode('utf-8')).digest()[:4], 'big')
    return choices[index % len(choices)]


def mission_modifier_for_run_offer(run, offer, *, challenge_slots=0, mission=None):
    """Resolve stable offer modifiers without duplicate visible choices."""
    if run is None or offer is None:
        return None
    try:
        offer_index = run.mission_offers.index(offer)
    except ValueError:
        return mission_modifier_for_offer(
            run.seed,
            run.stage,
            offer,
            owned_reward_ids=active_shop_reward_ids(run),
        )
    owned_reward_ids = active_shop_reward_ids(run)
    used_ids = set()
    resolved = None
    for index, current_offer in enumerate(
        run.mission_offers[:offer_index + 1]
    ):
        raw_modifier = _raw_run_offer_modifier(
            run,
            current_offer,
            index,
            challenge_slots=challenge_slots,
            owned_reward_ids=owned_reward_ids,
        )
        resolved = _unused_modifier(raw_modifier, used_ids, owned_reward_ids)
        if resolved is not None:
            used_ids.add(resolved.id)
    extra = _black_market_challenge(run, offer, resolved, mission)
    return _with_black_market_challenge(resolved, extra)


def active_mission_modifier(run, *, challenge_slots=0, mission=None):
    if run is None or not run.selected_mission_code:
        return None
    offer = next((
        item for item in run.mission_offers
        if item.mission_code == run.selected_mission_code
    ), None)
    return mission_modifier_for_run_offer(
        run, offer, challenge_slots=challenge_slots, mission=mission,
    )


def mission_blocks_shop_enemy_buffs(mission):
    """Protect missions where player-force buffs cannot be applied safely."""
    mission = mission if isinstance(mission, dict) else {}
    return bool(
        mission.get('no_build')
        or mission.get('true_no_build')
        or mission.get('build_classification') in {
            'true_no_build', 'no_build_production',
        }
    )


def shop_enemy_buff_block_reason(mission, mission_code=''):
    """Return the launch safety exception shown alongside Shop buff previews."""
    if str(mission_code) in MISSIONS_WITH_ENEMY_SCALING_DISABLED:
        return 'scripted-opening protection'
    if mission_blocks_shop_enemy_buffs(mission):
        return 'no-build protection'
    return ''


def _shop_enemy_maximum(run, reward):
    """Use player stat ceilings for enabled Endless native-unit bonuses."""
    effect_id = str(reward.get('enemy_effect_id') or '')
    settings = run.reward_settings.get('enemy_scaling') or {}
    allowed = settings.get('allowed_buff_ids')
    if allowed is not None and '*' not in allowed and effect_id not in allowed:
        return 0
    caps = settings.get('caps', {})
    maximum = max(0, int(caps.get(effect_id, reward.get('enemy_maximum', 0))))
    if reward.get('enemy_effect') == 'powerhouse':
        return min(maximum, int(reward['enemy_maximum']))
    if run.endless and maximum > 0 and reward.get('enemy_effect') == 'unit':
        buff_type = reward['unit_buff_type']
        player_maximum = (
            stacking_stack_limit(buff_type) if buff_type in BUFF_EFFECTS else None
        )
        if player_maximum is None:
            # Movement caps depend on the native unit's speed and category.
            # Enough existing player stacks reach every supported unit's cap.
            player_maximum = max((
                buff_stack_limit(candidate) or 0
                for candidate in REWARD_POOL
                if not candidate.get('enemy_reward')
                and candidate.get('buff_type') == buff_type
            ), default=0)
        if player_maximum:
            return player_maximum
    return maximum


def shop_enemy_scaling_entries(
    run, offer, mission, *, challenge_slots=0
):
    """Build capped, deterministic Shop enemy buffs for one mission offer."""
    if run is None or offer is None:
        return []
    if shop_enemy_buff_block_reason(mission, offer.mission_code):
        return []

    candidates = []
    effects = modifier_effects(run.modifiers)
    for _index in range(max(0, effects['enemy_armor_stacks'])):
        candidates.append((
            'AI T1 Unit Armor', 'Shop run modifier',
            'Superweapon Arms Race',
        ))

    mission_modifier = mission_modifier_for_run_offer(
        run, offer, challenge_slots=challenge_slots, mission=mission,
    )
    if mission_modifier is not None:
        if mission_modifier.enemy_reward_id:
            candidates.append((
                mission_modifier.enemy_reward_id,
                'Shop mission challenge',
                mission_modifier.title,
            ))
        extra = mission_modifier.extra_challenge
        if extra is not None:
            candidates.append((
                extra.enemy_reward_id,
                'Shop mission challenge',
                f'Black Market: {extra.title}',
            ))

    first_scaling_stage = 5
    maximum_progress_buffs = 9
    scaling_stage = int(run.stage) - first_scaling_stage
    scaling_span = max(1, int(run.run_length) - first_scaling_stage)
    progress_buffs = (
        0
        if scaling_stage < 0
        else 1 + scaling_stage * (maximum_progress_buffs - 1) // scaling_span
    )
    reward_ids = [
        'AI Infantry Armor',
        'AI Vehicle Armor',
        'AI Aircraft Armor',
        'AI Defense Armor',
        'AI Infantry Production',
        'AI Vehicle Production',
        'AI Aircraft Production',
        'AI Defense Production',
        'AI T1 Unit Health',
        'AI T1 Unit Armor',
        'AI T1 Unit Firepower',
        'AI T1 Unit Fire Rate',
        'AI T1 Unit Mobility',
        'AI Enemy Powerhouses',
    ]
    if int(run.stage) >= 8:
        reward_ids.extend((
            'AI T2 Unit Health',
            'AI T2 Unit Armor',
            'AI T2 Unit Firepower',
            'AI T2 Unit Fire Rate',
        ))
    if int(run.stage) >= int(run.run_length):
        reward_ids.extend((
            'AI T3 Unit Health',
            'AI T3 Unit Armor',
            'AI T3 Unit Firepower',
            'AI T3 Unit Fire Rate',
        ))
    reward_ids = tuple(reward_ids)
    stream = (
        f'shop_enemy_scaling\0{run.seed}\0{int(run.stage)}\0'
        f'{offer.mission_code}'
    ).encode('utf-8')
    first = sha256(stream).digest()[0] % len(reward_ids)
    for index in range(progress_buffs):
        candidates.append((
            reward_ids[(first + index) % len(reward_ids)],
            'Shop stage scaling',
            f'Stage {run.stage}/{run.run_length}',
        ))

    if effects['force_enemy_challenge']:
        # Keep Hardcore's extra buff separate from its forced mission challenge
        # and the normal stage scaling. Each mission gets a stable draw.
        used_effect_ids = {
            canonical_reward_for_id(reward_id).get('enemy_effect_id')
            for reward_id, _, _ in candidates
        }
        stream = (
            f'shop_hardcore_extra_buff\0{run.seed}\0{int(run.stage)}\0'
            f'{offer.mission_code}'
        ).encode('utf-8')
        start = (
            int.from_bytes(sha256(stream).digest()[:2], 'big')
            % len(reward_ids)
        )
        for offset in range(len(reward_ids)):
            reward_id = reward_ids[(start + offset) % len(reward_ids)]
            effect_id = canonical_reward_for_id(reward_id).get(
                'enemy_effect_id'
            )
            if effect_id not in used_effect_ids:
                candidates.append((reward_id, 'Shop Hardcore', 'Hardcore'))
                break

    if run.endless:
        rewards = sorted(
            (reward for reward in REWARD_POOL if reward.get('enemy_reward')),
            key=lambda reward: str(reward.get('enemy_effect_id') or ''),
        )
        stack_counts = Counter(
            str(canonical_reward_for_id(item[0]).get('enemy_effect_id') or '')
            for item in candidates
        )
        for index in range(2 * max(0, int(run.stage) - 10)):
            available = [
                reward for reward in rewards
                if True
                and stack_counts[str(reward.get('enemy_effect_id') or '')] <
                _shop_enemy_maximum(run, reward)
            ]
            if not available:
                break
            digest = sha256(
                f'{run.seed}:shop_endless_enemy:{index}'.encode('utf-8')
            ).digest()
            reward = available[int.from_bytes(digest[:4], 'big') % len(available)]
            stack_counts[str(reward.get('enemy_effect_id') or '')] += 1
            candidates.append((
                str(reward['name']), 'Shop Endless Mode',
                f'Endless stage {run.stage}',
            ))

    entries = []
    counts = Counter()
    for reward_id, source, earned_from in candidates:
        reward = canonical_reward_for_id(reward_id)
        effect_id = str(reward.get('enemy_effect_id') or '')
        maximum = _shop_enemy_maximum(run, reward)
        if not effect_id or counts[effect_id] >= maximum:
            continue
        counts[effect_id] += 1
        if run.endless and reward.get('enemy_effect') == 'unit':
            reward = {
                **reward,
                'enemy_maximum': maximum,
                'enemy_player_unit_limits': True,
                '_runtime_canonical': True,
            }
        entries.append({
            'reward': reward,
            'source': source,
            'earned_from': earned_from,
        })
    return entries
