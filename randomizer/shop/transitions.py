"""Pure Shop run lifecycle transitions and idempotency rules."""

from dataclasses import dataclass, replace
from collections import Counter
from hashlib import sha256

from .active import active_shop_rewards, active_shop_tech_ids
from .archipelago import ap_automatic_reward_ids
from .config import SHOP_CONFIG
from .catalogue import (
    canonical_reward_for_id,
    catalogue_entry,
    shop_catalogue,
    shop_entry_excluded,
    shop_entry_available,
)
from .economy import mission_reward, starting_run_coins
from .mission_modifiers import mission_modifier_for_run_offer
from .modifiers import (
    modifier_allows_faction_pool,
    modifier_allows_loadout_entry,
    modifier_allows_shop_offer,
    modifier_effects,
)
from .meta import validate_starting_loadout
from .model import (
    BuffPurchase,
    CurrencyReward,
    MissionOffer,
    RunStatus,
    ShopModeConfig,
    ShopProfile,
    ShopRewardType,
    ShopRun,
)
from .state import normalize_shop_run


class ShopTransitionError(ValueError):
    """Raised when an event conflicts with persisted Shop run state."""


@dataclass(frozen=True)
class StartRunTransition:
    profile: ShopProfile
    run: ShopRun
    transaction_id: str


@dataclass(frozen=True)
class VictoryTransition:
    profile: ShopProfile
    run: ShopRun
    reward: CurrencyReward
    victory_key: str
    changed: bool
    mystery_box_reward_id: str | None = None


@dataclass(frozen=True)
class FailureTransition:
    run: ShopRun
    changed: bool
    profile: ShopProfile | None = None
    revived: bool = False
    salvaged_run_coins: int = 0
    gem_dividend_meta_coins: int = 0


def _gem_dividend(profile, remaining_ore, config):
    if profile is None:
        return 0
    ore_per_gem = int(
        config.permanent_upgrades['gem_dividend'].effects['ore_per_gem']
    )
    return (
        profile.upgrade_level('gem_dividend')
        * (max(0, remaining_ore) // ore_per_gem)
    )


def _mystery_box_upgrade(run):
    """Award one eligible upgrade without unlocking any new TechnoType."""
    owned_types = set(active_shop_tech_ids(run))
    stacks = Counter(reward.get('name') for reward in active_shop_rewards(run))
    enabled = run.reward_settings.get('enabled_buff_types')
    by_target = {}
    for entry in shop_catalogue():
        if entry.reward_type is not ShopRewardType.UNIT_BUFF or entry.target_id not in owned_types:
            continue
        if entry.stack_limit is not None and stacks[entry.reward_id] >= entry.stack_limit:
            continue
        if shop_entry_excluded(entry, run.reward_settings):
            continue
        reward = canonical_reward_for_id(entry.reward_id)
        if enabled is not None and reward.get('buff_type') not in enabled:
            continue
        by_target.setdefault(entry.target_id, []).append(entry.reward_id)
    if not by_target:
        return run, None

    def roll(label, choices):
        return min(choices, key=lambda value: (
            sha256(f'{run.seed}:{run.stage}:mystery_box:{label}:{value}'.encode('utf-8')).digest(),
            value,
        ))

    unit_id = roll('unit', by_target)
    reward_id = roll('upgrade', by_target[unit_id])
    existing = {buff.reward_id: buff.stacks for buff in run.run_buffs}
    existing[reward_id] = existing.get(reward_id, 0) + 1
    return replace(run, run_buffs=tuple(
        BuffPurchase(key, stacks) for key, stacks in existing.items()
    )), reward_id


def victory_key(run_id, stage, mission_code):
    mission_code = str(mission_code or '').upper()
    if not run_id or not mission_code:
        raise ValueError('Victory key requires run_id and mission_code')
    return f'{run_id}:{int(stage)}:{mission_code}:victory'


def _victory_already_rewarded(run, mission_code):
    if run.mission_committed and run.selected_mission_code == mission_code:
        return victory_key(run.run_id, run.stage, mission_code) in run.rewarded_victories
    return any(
        key.startswith(f'{run.run_id}:')
        and key.endswith(f':{mission_code}:victory')
        for key in run.rewarded_victories
    )


def _random_starting_unit_unlocks(
    profile,
    *,
    seed,
    faction_filter,
    reward_mode,
    reward_settings,
    modifier_ids,
    selected_reward_ids,
    starter_tech_ids,
    ap_entitlement_ids,
    config,
):
    """Choose deterministic extra unit access without duplicate starters."""
    selected_reward_ids = {str(item) for item in selected_reward_ids}
    excluded_targets = {
        str(item).upper() for item in starter_tech_ids if str(item)
    }
    excluded_targets.update(
        str(item).upper()
        for item in reward_settings.get('excluded_unit_access_ids', ())
        if str(item)
    )
    already_active = set(selected_reward_ids)
    for reward_id in ap_automatic_reward_ids(ap_entitlement_ids):
        entry = catalogue_entry(canonical_reward_for_id(reward_id))
        if entry is not None and entry.reward_type is ShopRewardType.UNIT_ACCESS:
            already_active.add(entry.reward_id)
            excluded_targets.add(entry.target_id)
    for reward_id in selected_reward_ids:
        entry = catalogue_entry(canonical_reward_for_id(reward_id))
        if entry is not None:
            excluded_targets.add(entry.target_id)

    selected = []
    for tier_number in (1, 2, 3):
        upgrade_id = f'random_tier_{tier_number}_unlock'
        definition = config.permanent_upgrades[upgrade_id]
        count = (
            profile.upgrade_level(upgrade_id)
            * int(definition.effects['unlocks_per_level'])
        )
        tier = f'tier_{tier_number}'
        candidates = []
        for entry in shop_catalogue():
            if (
                entry.reward_type is not ShopRewardType.UNIT_ACCESS
                or entry.tier != tier
                or entry.reward_id in already_active
                or entry.target_id in excluded_targets
            ):
                continue
            reward = canonical_reward_for_id(entry.reward_id)
            if not shop_entry_available(
                entry,
                campaign_filter=faction_filter,
                reward_mode=reward_mode,
                strict_faction=bool(
                    reward_settings.get('shop_faction_filter')
                ),
            ) or not modifier_allows_shop_offer(
                entry, reward, modifier_ids
            ):
                continue
            candidates.append(entry)
        candidates.sort(key=lambda entry: sha256(
            f'{seed}:random-starting-unlock:{tier}:{entry.reward_id}'.encode(
                'utf-8'
            )
        ).digest())
        for entry in candidates[:count]:
            selected.append(entry.reward_id)
            already_active.add(entry.reward_id)
            excluded_targets.add(entry.target_id)
    return tuple(selected)


def start_new_run(
    profile,
    *,
    run_id,
    seed,
    mission_offers,
    campaign_filter='All Campaigns',
    reward_mode='Standard',
    reward_settings=None,
    eligible_mission_codes=(),
    allow_repeats=False,
    starter_tech_ids=(),
    starting_unit_ids=(),
    starting_defense_ids=(),
    selected_reward_ids=(),
    permanent_power_reward_ids=(),
    permanent_buffs=(),
    permanent_entitlement_ids=(),
    permanent_power_entitlement_ids=(),
    ap_entitlement_ids=(),
    ap_identity=None,
    modifiers=(),
    starting_draft_buffs=(),
    maximum_extra_units=None,
    config: ShopModeConfig = SHOP_CONFIG,
):
    run_id = str(run_id or '')
    seed = str(seed or '')
    if not run_id or not seed:
        raise ShopTransitionError('New Shop run requires run_id and seed')
    offers = tuple(mission_offers)
    if not offers or len(offers) > config.mission_offer_count or any(
        not isinstance(offer, MissionOffer) for offer in offers
    ):
        raise ShopTransitionError('New Shop run has invalid mission choices')
    ap_entitlements = tuple(
        str(reward_id) for reward_id in ap_entitlement_ids if str(reward_id)
    )
    modifier_ids = tuple(dict.fromkeys(
        str(modifier_id) for modifier_id in modifiers if str(modifier_id)
    ))
    if 'black_market' in modifier_ids:
        raise ShopTransitionError('Black Market is no longer available')
    unknown_modifiers = [
        modifier_id for modifier_id in modifier_ids
        if modifier_id not in config.modifiers
    ]
    if unknown_modifiers:
        raise ShopTransitionError(
            f'Unknown Shop run modifier IDs: {unknown_modifiers}'
        )
    entitlements = tuple(permanent_entitlement_ids) + ap_entitlements
    loadout = validate_starting_loadout(
        starter_tech_ids=starter_tech_ids,
        selected_reward_ids=selected_reward_ids,
        entitled_reward_ids=entitlements,
        maximum_extra_units=maximum_extra_units,
        config=config,
    )
    if not loadout.allowed:
        raise ShopTransitionError(
            f'Invalid Shop starting loadout: {loadout.result.value}'
        )
    restricted_loadout = [
        reward_id for reward_id in loadout.selected_reward_ids
        for reward in [canonical_reward_for_id(reward_id)]
        for entry in [catalogue_entry(reward)]
        if not modifier_allows_loadout_entry(
            entry, reward, modifier_ids
        )
    ]
    if restricted_loadout:
        raise ShopTransitionError(
            'Low-Tech War does not allow Tier 3 units in the permanent '
            'starting loadout: '
            + ', '.join(restricted_loadout)
        )
    power_entitlements = {
        str(reward_id) for reward_id in permanent_power_entitlement_ids
        if str(reward_id)
    }
    permanent_powers = tuple(dict.fromkeys(
        str(reward_id) for reward_id in permanent_power_reward_ids
        if str(reward_id)
    ))
    invalid_powers = []
    for reward_id in permanent_powers:
        entry = catalogue_entry(canonical_reward_for_id(reward_id))
        if (
            reward_id not in power_entitlements
            or entry is None
            or entry.reward_type is not ShopRewardType.POWER_ACCESS
        ):
            invalid_powers.append(reward_id)
    if invalid_powers:
        raise ShopTransitionError(
            'Invalid permanent Shop power loadout: '
            + ', '.join(invalid_powers)
        )
    reward_settings = dict(reward_settings or {})
    faction_filter = str(
        reward_settings.get('shop_faction_filter') or campaign_filter
    )
    if not modifier_allows_faction_pool(modifier_ids, faction_filter):
        raise ShopTransitionError(
            'Faction Roulette requires the All Factions Shop pool'
        )
    unavailable_loadout = [
        reward_id for reward_id in loadout.selected_reward_ids
        if not shop_entry_available(
            catalogue_entry(canonical_reward_for_id(reward_id)),
            campaign_filter=faction_filter,
            reward_mode=reward_mode,
            strict_faction=bool(reward_settings.get('shop_faction_filter')),
        )
    ]
    unavailable_loadout.extend(
        reward_id for reward_id in permanent_powers
        if not shop_entry_available(
            catalogue_entry(canonical_reward_for_id(reward_id)),
            campaign_filter=faction_filter,
            reward_mode=reward_mode,
            strict_faction=bool(reward_settings.get('shop_faction_filter')),
        )
    )
    if unavailable_loadout:
        raise ShopTransitionError(
            'Shop starting loadout is unavailable for current campaign: '
            + ', '.join(unavailable_loadout)
        )
    random_unlocks = _random_starting_unit_unlocks(
        profile,
        seed=seed,
        faction_filter=faction_filter,
        reward_mode=reward_mode,
        reward_settings=reward_settings,
        modifier_ids=modifier_ids,
        selected_reward_ids=loadout.selected_reward_ids,
        starter_tech_ids=starter_tech_ids,
        ap_entitlement_ids=ap_entitlements,
        config=config,
    )
    updated_profile = replace(
        profile,
        lifetime_runs_started=profile.lifetime_runs_started + 1,
        salvaged_run_coins=0,
    )
    initial_ore = min(
        config.maximum_starting_ore,
        starting_run_coins(
            starting_capital_level=profile.upgrade_level('starting_capital'),
            modifiers=modifier_ids,
            config=config,
        ) + profile.salvaged_run_coins,
    )
    if 'emergency_loan' in modifier_ids:
        without_loan = min(
            config.maximum_starting_ore,
            starting_run_coins(
                starting_capital_level=profile.upgrade_level('starting_capital'),
                modifiers=tuple(
                    item for item in modifier_ids if item != 'emergency_loan'
                ),
                config=config,
            ) + profile.salvaged_run_coins,
        )
        reward_settings['shop_emergency_loan_ore'] = max(0, initial_ore - without_loan)
    run = ShopRun(
        run_id=run_id,
        seed=seed,
        status=RunStatus.ACTIVE,
        stage=1,
        run_length=(len(reward_settings['classic_mission_order'])
                    if reward_settings.get('classic_mission_order') else config.run_length),
        run_coins=initial_ore,
        campaign_filter=str(campaign_filter or 'All Campaigns'),
        reward_mode=str(reward_mode or 'Standard'),
        reward_settings=reward_settings,
        allow_repeats=bool(allow_repeats),
        eligible_mission_codes=tuple(dict.fromkeys(
            str(code).upper() for code in eligible_mission_codes if str(code)
        )),
        starting_unit_ids=tuple(dict.fromkeys(
            str(unit_id).upper()
            for unit_id in starting_unit_ids
            if str(unit_id)
        )),
        starting_defense_ids=tuple(dict.fromkeys(
            str(unit_id).upper()
            for unit_id in starting_defense_ids
            if str(unit_id)
        )),
        selected_permanent_units=loadout.selected_reward_ids,
        random_starting_unit_unlocks=random_unlocks,
        permanent_power_unlocks_snapshot=permanent_powers,
        permanent_buffs_snapshot=tuple(permanent_buffs),
        starting_draft_buffs=tuple(starting_draft_buffs),
        ap_identity=str(ap_identity or '') or None,
        ap_entitlements_snapshot=ap_entitlements,
        mission_offers=offers,
        modifiers=modifier_ids,
    )
    from .permanent import complete_permanent_buff_snapshot
    run = complete_permanent_buff_snapshot(run, profile)
    run = normalize_shop_run(run.to_dict(), config=config)
    return StartRunTransition(
        updated_profile,
        run,
        f'{run_id}:start',
    )


def merge_archipelago_entitlements(run, ap_identity, reward_ids):
    """Add newly received items for the AP identity bound to an active run."""
    identity = str(ap_identity or '')
    if (
        run.status is not RunStatus.ACTIVE
        or not identity
        or run.ap_identity != identity
    ):
        return run
    incoming = tuple(
        str(reward_id) for reward_id in reward_ids if str(reward_id)
    )
    existing_counts = Counter(run.ap_entitlements_snapshot)
    incoming_counts = Counter(incoming)
    missing_counts = incoming_counts - existing_counts
    if not missing_counts:
        return run
    additions = []
    for reward_id in incoming:
        if missing_counts[reward_id] > 0:
            additions.append(reward_id)
            missing_counts[reward_id] -= 1
    return replace(
        run,
        ap_entitlements_snapshot=(
            run.ap_entitlements_snapshot + tuple(additions)
        ),
    )


def select_mission(run, mission_code):
    mission_code = str(mission_code or '').upper()
    if run.status is not RunStatus.ACTIVE:
        raise ShopTransitionError('Only an active Shop run can select a mission')
    if run.mission_committed:
        if run.selected_mission_code == mission_code:
            return run
        raise ShopTransitionError(
            'Current Shop stage already committed to mission '
            f'{run.selected_mission_code}'
        )
    if mission_code not in {offer.mission_code for offer in run.mission_offers}:
        raise ShopTransitionError(
            f'Mission {mission_code!r} is not a current mission choice'
        )
    return replace(run, selected_mission_code=mission_code)


def reroll_missions(
    run,
    mission_offers,
    *,
    maximum_rerolls,
    replaced_mission_code=None,
    config: ShopModeConfig = SHOP_CONFIG,
):
    if run.status is not RunStatus.ACTIVE:
        raise ShopTransitionError('Only an active Shop run can reroll missions')
    if run.mission_committed:
        raise ShopTransitionError('Cannot reroll after a mission is committed')
    maximum_rerolls = max(0, int(maximum_rerolls))
    if run.rerolls_used >= maximum_rerolls:
        raise ShopTransitionError('No Mission Rerolls remain')
    offers = tuple(mission_offers)
    if not offers or len(offers) > config.mission_offer_count or any(
        not isinstance(offer, MissionOffer) for offer in offers
    ):
        raise ShopTransitionError('Shop reroll produced invalid mission choices')
    replaced_mission_code = str(replaced_mission_code or '').upper()
    if replaced_mission_code:
        old_codes = {offer.mission_code for offer in run.mission_offers}
        new_codes = {offer.mission_code for offer in offers}
        if (
            replaced_mission_code not in old_codes
            or len(offers) != len(run.mission_offers)
            or old_codes - {replaced_mission_code}
            != new_codes.intersection(old_codes - {replaced_mission_code})
            or replaced_mission_code in new_codes
        ):
            raise ShopTransitionError(
                'Shop reroll must replace only selected mission choice'
            )
    return replace(
        run,
        rerolls_used=run.rerolls_used + 1,
        mission_offers=offers,
        selected_mission_code=(
            None
            if not replaced_mission_code
            or run.selected_mission_code == replaced_mission_code
            else run.selected_mission_code
        ),
        assisted_mission_code=(
            None
            if run.assisted_mission_code == replaced_mission_code
            else run.assisted_mission_code
        ),
    )


def apply_mission_difficulty_assist(
    run, mission_code, *, maximum_assists
):
    mission_code = str(mission_code or '').upper()
    if run.status is not RunStatus.ACTIVE:
        raise ShopTransitionError('Only an active Shop run can ease a mission')
    if run.mission_committed:
        raise ShopTransitionError('Cannot ease a committed mission')
    if mission_code not in {offer.mission_code for offer in run.mission_offers}:
        raise ShopTransitionError('Mission is not a current mission choice')
    if run.assisted_mission_code:
        raise ShopTransitionError(
            'One mission is already eased for this Shop stage'
        )
    if run.difficulty_assists_used >= max(0, int(maximum_assists)):
        raise ShopTransitionError('No Mission Difficulty Assists remain')
    return replace(
        run,
        difficulty_assists_used=run.difficulty_assists_used + 1,
        assisted_mission_code=mission_code,
    )


def commit_selected_mission(run, mission_code):
    mission_code = str(mission_code or '').upper()
    if run.status is not RunStatus.ACTIVE:
        raise ShopTransitionError('Only an active Shop run can commit a mission')
    if run.mission_committed:
        if run.selected_mission_code == mission_code:
            return run
        raise ShopTransitionError(
            'Current Shop stage already committed to mission '
            f'{run.selected_mission_code}'
        )
    offered = {offer.mission_code for offer in run.mission_offers}
    if mission_code not in offered:
        raise ShopTransitionError(
            f'Mission {mission_code!r} is not a current mission choice'
        )
    if not run.allow_repeats and mission_code in set(run.completed_missions):
        raise ShopTransitionError(
            f'Mission {mission_code!r} is already completed in this run'
        )
    return replace(
        run,
        selected_mission_code=mission_code,
        mission_committed=True,
    )


def apply_mission_victory(
    profile,
    run,
    mission_code,
    *,
    next_offers=(),
    mission=None,
    config: ShopModeConfig = SHOP_CONFIG,
):
    mission_code = str(mission_code or '').upper()
    if _victory_already_rewarded(run, mission_code):
        existing_key = (
            victory_key(run.run_id, run.stage, mission_code)
            if run.mission_committed and run.selected_mission_code == mission_code
            else next(
                key for key in reversed(run.rewarded_victories)
                if key.startswith(f'{run.run_id}:')
                and key.endswith(f':{mission_code}:victory')
            )
        )
        return VictoryTransition(
            profile, run, CurrencyReward(), existing_key, False
        )
    if run.status is not RunStatus.ACTIVE:
        raise ShopTransitionError('Only an active Shop run can record victory')
    if not run.mission_committed or run.selected_mission_code != mission_code:
        raise ShopTransitionError(
            f'Mission {mission_code!r} is not committed for current Shop stage'
        )
    offer = next(
        (
            offer for offer in run.mission_offers
            if offer.mission_code == mission_code
        ),
        None,
    )
    if offer is None:
        raise ShopTransitionError(
            f'Committed mission {mission_code!r} is missing from mission choices'
        )
    final_victory = run.stage == run.run_length and not run.endless
    next_offers = tuple(next_offers)
    if final_victory:
        if next_offers:
            raise ShopTransitionError('Completed Shop run cannot create more offers')
    elif not next_offers or len(next_offers) > config.mission_offer_count:
        raise ShopTransitionError(
            'Next Shop stage requires valid mission choices'
        )
    completed_codes = set() if run.allow_repeats else set(run.completed_missions) | {mission_code}
    if any(
        not isinstance(next_offer, MissionOffer)
        or next_offer.mission_code in completed_codes
        for next_offer in next_offers
    ):
        raise ShopTransitionError(
            'Next Shop stage contains invalid mission-choice data'
        )

    reward = mission_reward(
        offer.economy_class,
        victory_coin_bonus_level=profile.upgrade_level(
            'victory_run_coin_bonus'
        ),
        modifiers=run.modifiers,
        run=run,
        mission_modifier=mission_modifier_for_run_offer(
            run,
            offer,
            mission=mission,
            challenge_slots=profile.upgrade_level(
                'permanent_challenge_slots'
            ),
        ),
        challenge_hunter_level=profile.upgrade_level('challenge_hunter'),
        config=config,
    )
    if final_victory:
        completion_bonus = (
            config.run_completion_meta_coins
            + len(tuple(dict.fromkeys(run.modifiers)))
            * config.run_completion_modifier_meta_coins
        )
        reward = replace(
            reward,
            meta_coins=reward.meta_coins + completion_bonus,
            run_completion_meta_coins=completion_bonus,
        )
    if final_victory or run.endless:
        dividend = _gem_dividend(
            profile, run.run_coins + reward.run_coins, config
        )
        if dividend:
            reward = replace(
                reward,
                meta_coins=reward.meta_coins + dividend,
                gem_dividend_meta_coins=dividend,
            )
    key = victory_key(run.run_id, run.stage, mission_code)
    updated_profile = replace(
        profile,
        meta_coins=profile.meta_coins + reward.meta_coins,
        lifetime_meta_coins_earned=(
            profile.lifetime_meta_coins_earned + reward.meta_coins
        ),
        lifetime_missions_completed=profile.lifetime_missions_completed + 1,
        lifetime_runs_completed=(
            profile.lifetime_runs_completed + (1 if final_victory else 0)
        ),
    )
    effects = modifier_effects(run.modifiers, config)
    carried_ore = (
        0 if effects['liquidate_ore_after_victory'] else run.run_coins
    )
    expire_stock_lock = bool(
        run.stock_lock_stage is not None
        and run.stock_lock_stage < run.stage
    )
    updated_run = replace(
        run,
        status=RunStatus.COMPLETED if final_victory else RunStatus.ACTIVE,
        stage=run.stage if final_victory else run.stage + 1,
        run_length=(run.run_length + 1 if run.endless else run.run_length),
        run_coins=carried_ore + reward.run_coins,
        run_purchases=(
            () if effects['reset_run_purchases_after_victory']
            else run.run_purchases
        ),
        run_buffs=(
            () if effects['reset_run_purchases_after_victory']
            else run.run_buffs
        ),
        mission_offers=() if final_victory else next_offers,
        selected_mission_code=None,
        mission_committed=False,
        assisted_mission_code=None,
        completed_missions=run.completed_missions + (mission_code,),
        rewarded_victories=run.rewarded_victories + (key,),
        stock_lock_reward_id=(
            None if expire_stock_lock else run.stock_lock_reward_id
        ),
        stock_lock_stage=None if expire_stock_lock else run.stock_lock_stage,
    )
    mystery_box_reward_id = None
    if not final_victory and effects['mystery_box']:
        updated_run, mystery_box_reward_id = _mystery_box_upgrade(updated_run)
    updated_run = normalize_shop_run(updated_run.to_dict(), config=config)
    return VictoryTransition(
        updated_profile, updated_run, reward, key, True,
        mystery_box_reward_id=mystery_box_reward_id,
    )


def apply_mission_failure(
    run,
    mission_code,
    *,
    profile=None,
    maximum_emergency_revivals=0,
    revival_offers=(),
    salvage_run_coins=0,
    maximum_salvaged_run_coins=0,
    config: ShopModeConfig = SHOP_CONFIG,
):
    mission_code = str(mission_code or '').upper()
    if run.status is RunStatus.FAILED:
        if run.failed_mission_code == mission_code:
            return FailureTransition(run, False, profile)
        raise ShopTransitionError('Shop run already failed on another mission')
    if run.status is not RunStatus.ACTIVE:
        raise ShopTransitionError('Only an active Shop run can record failure')
    if not run.mission_committed or run.selected_mission_code != mission_code:
        raise ShopTransitionError(
            f'Mission {mission_code!r} is not committed for current Shop stage'
        )
    revival_offers = tuple(revival_offers)
    if run.emergency_revivals_used < max(0, int(maximum_emergency_revivals)):
        if not revival_offers or any(
            not isinstance(offer, MissionOffer) for offer in revival_offers
        ):
            raise ShopTransitionError(
                'Emergency Revival requires replacement mission choices'
            )
        revived = replace(
            run,
            emergency_revivals_used=run.emergency_revivals_used + 1,
            mission_offers=revival_offers,
            selected_mission_code=None,
            mission_committed=False,
            assisted_mission_code=None,
        )
        return FailureTransition(revived, True, profile, True, 0)
    failed = replace(
        run,
        status=RunStatus.FAILED,
        failed_mission_code=mission_code,
        failed_stage=run.stage,
    )
    salvage = min(
        max(0, int(maximum_salvaged_run_coins)),
        run.run_coins,
        max(0, int(salvage_run_coins)),
    )
    dividend = _gem_dividend(profile, run.run_coins, config)
    updated_profile = (
        replace(
            profile,
            salvaged_run_coins=salvage,
            meta_coins=profile.meta_coins + dividend,
            lifetime_meta_coins_earned=(
                profile.lifetime_meta_coins_earned + dividend
            ),
        )
        if profile is not None else None
    )
    return FailureTransition(
        failed, True, updated_profile, False, salvage, dividend
    )


def abandon_run(run):
    """End an active run without treating an offered mission as failed."""
    if run.status is not RunStatus.ACTIVE:
        raise ShopTransitionError('Only an active Shop run can be given up')
    abandoned = replace(
        run,
        status=RunStatus.FAILED,
        mission_offers=(),
        selected_mission_code=None,
        mission_committed=False,
        failed_mission_code='GAVE_UP',
        failed_stage=run.stage,
    )
    return FailureTransition(abandoned, True)
