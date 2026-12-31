"""Pure aggregation of configured Shop Mode modifier effects."""

from fractions import Fraction
from hashlib import sha256

from randomizer.missions.catalogue import normalize_faction

from .config import SHOP_CONFIG
from .model import ShopModeConfig


def modifier_effects(modifier_ids, config: ShopModeConfig = SHOP_CONFIG):
    """Combine selected modifier fields in stable input order.

    Percent effects multiply. Flat effects add. Unknown IDs fail instead of
    silently changing a saved run's balance.
    """
    effects = {
        'starting_run_coins_flat': 0,
        'run_reward_percent': Fraction(1, 1),
        'run_reward_flat': 0,
        'meta_reward_percent': Fraction(1, 1),
        'meta_reward_flat': 0,
        'shop_price_percent': Fraction(1, 1),
        'shop_price_flat': 0,
        'hidden_offer_count': 0,
        'player_damage_percent': Fraction(1, 1),
        'player_armor_percent': Fraction(1, 1),
        'production_time_percent': Fraction(1, 1),
        'combat_production_time_percent': Fraction(1, 1),
        'player_cost_percent': Fraction(1, 1),
        'support_recharge_percent': Fraction(1, 1),
        'unit_inventory_flat': 0,
        'power_inventory_flat': 0,
        'production_roulette': 0,
        'starter_veteran': 0,
        'starter_unit_count_flat': 0,
        'disable_rerolls': 0,
        'disable_assists': 0,
        'disable_revivals': 0,
        'mission_starting_credits_flat': 0,
        'mission_offer_count_flat': 0,
        'liquidate_ore_after_victory': 0,
        'reset_run_purchases_after_victory': 0,
        'challenge_meta_reward_percent': Fraction(1, 1),
        'normal_run_reward_percent': Fraction(1, 1),
        'normal_run_reward_flat': 0,
        'exclude_tier_3_offers': 0,
        'exclude_special_offers': 0,
        'exclude_power_offers': 0,
        'cross_faction_power_offers': 0,
        'enemy_armor_stacks': 0,
        'mystery_box': 0,
        'faction_loyalty_discount_ore': 0,
        'specialization_bonus_ore': 0,
        'flash_sale_ore': 0,
        'risk_challenge_ore': 0,
        'loan_repayment_ore': 0,
        'black_market_challenge': 0,
        'force_hardest_difficulty': 0,
        'force_enemy_challenge': 0,
        'rotate_shop_faction': 0,
        'demolition_charges': 0,
        'melee_fighters': 0,
        'one_shot_one_kill': 0,
    }
    seen = set()
    for modifier_id in modifier_ids or ():
        modifier_id = str(modifier_id)
        if modifier_id in seen:
            continue
        seen.add(modifier_id)
        definition = config.modifiers.get(modifier_id)
        if definition is None:
            raise ValueError(f'Unknown Shop Mode modifier: {modifier_id!r}')
        for key, value in definition.effects.items():
            if key.endswith('_percent'):
                effects[key] *= Fraction(int(value), 100)
            else:
                effects[key] += int(value)
    return effects


def modifier_difficulty(modifier_ids):
    """Return one visible difficulty point per distinct modifier."""
    return len(tuple(dict.fromkeys(str(item) for item in modifier_ids or ())))


SHOP_FACTION_ROTATION = ('Allies', 'Soviets', 'Epsilon', 'Foehn')

PRODUCTION_RESTRICTIONS = ('aircraft', 'vehicles', 'infantry', 'naval')
PRODUCTION_RESTRICTION_LABELS = {
    'aircraft': 'Grounded: no aircraft or airfields',
    'vehicles': 'Out of Gas: no vehicles or war factories',
    'infantry': 'Manpower Shortage: no infantry or barracks',
    'naval': 'Aquaphobia: no boats, hovercraft, or shipyards',
}


def stage_production_restrictions(run):
    """Choose stable stage restrictions; Hardcore blocks two categories."""
    if run is None or 'you_shall_not_build' not in run.modifiers:
        return ()
    ranked = sorted(
        PRODUCTION_RESTRICTIONS,
        key=lambda category: sha256(
            f'{run.seed}:production-roulette:{category}'.encode(
                'utf-8'
            )
        ).digest(),
    )
    start = (max(1, int(run.stage)) - 1) % len(ranked)
    count = 2 if 'hardcore' in run.modifiers else 1
    return tuple(ranked[(start + index) % len(ranked)] for index in range(count))


def shop_faction_rotation(run_key):
    """Return one deterministic random faction order for a Shop run."""
    run_key = str(run_key or '')
    if not run_key:
        return SHOP_FACTION_ROTATION
    return tuple(sorted(
        SHOP_FACTION_ROTATION,
        key=lambda faction: sha256(
            f'{run_key}:faction-roulette:{faction}'.encode('utf-8')
        ).digest(),
    ))


_FLASH_SALE_CATEGORIES = {
    'unit_buff': 'Unit and building upgrades',
    'power_access': 'Power unlocks',
    'unit_access': 'Unit and building unlocks',
    'power_buff': 'Power upgrades',
}


def loyalty_faction(run):
    """Use the run's fixed faction or assign one for a mixed campaign."""
    selected = run.reward_settings.get('shop_faction_filter') or run.campaign_filter
    return normalize_faction(selected) or shop_faction_rotation(
        f'{run.seed}:{run.run_id}'
    )[0]


def flash_sale_category(run):
    """Rotate through each category once every four stages."""
    categories = tuple(_FLASH_SALE_CATEGORIES)
    start = sha256(f'{run.seed}:flash_sale'.encode('utf-8')).digest()[0]
    return categories[(start + run.stage - 1) % len(categories)]


def shop_modifier_discount(entry, run, current_stacks, config):
    """Use the same contextual discounts in the shop and purchase service."""
    pricing_modifiers = {'faction_loyalty', 'specialization_bonus', 'flash_sale'}
    if run is None or not pricing_modifiers.intersection(run.modifiers):
        return 0
    effects = modifier_effects(run.modifiers, config)
    reward_type = entry.reward_type.value
    discount = 0
    if effects['faction_loyalty_discount_ore'] and loyalty_faction(run) in entry.factions:
        discount += effects['faction_loyalty_discount_ore']
    if current_stacks and reward_type in {'unit_buff', 'power_buff'}:
        discount += effects['specialization_bonus_ore']
    if effects['flash_sale_ore'] and reward_type == flash_sale_category(run):
        discount += effects['flash_sale_ore']
    return discount


def shop_pricing_modifier_lines(run, config: ShopModeConfig = SHOP_CONFIG):
    lines = []
    effects = modifier_effects(run.modifiers, config)
    if effects['faction_loyalty_discount_ore']:
        lines.append(f'Faction Loyalty: {loyalty_faction(run)}')
    if effects['flash_sale_ore']:
        lines.append(f'Flash Sale: {_FLASH_SALE_CATEGORIES[flash_sale_category(run)]}')
    return tuple(lines)


def modifier_shop_faction(
    modifier_ids, stage, default='All Campaigns', run_key=''
):
    """Return stage-local stock faction for Faction Roulette."""
    effects = modifier_effects(modifier_ids)
    if not effects['rotate_shop_faction']:
        return str(default or 'All Campaigns')
    rotation = shop_faction_rotation(run_key)
    return rotation[
        (max(1, int(stage)) - 1) % len(rotation)
    ]


def modifier_allows_faction_pool(modifier_ids, faction_filter):
    """Faction Roulette requires the unrestricted four-faction pool."""
    return not (
        modifier_effects(modifier_ids)['rotate_shop_faction']
        and str(faction_filter) != 'All Campaigns'
    )


def modifier_allows_shop_offer(entry, reward, modifier_ids):
    """Apply run-wide access-offer exclusions."""
    effects = modifier_effects(modifier_ids)
    reward_type = getattr(entry.reward_type, 'value', entry.reward_type)
    if reward_type == 'power_access':
        return not effects['exclude_power_offers']
    if reward_type != 'unit_access':
        return True
    if effects['exclude_tier_3_offers'] and entry.tier == 'tier_3':
        return False
    if effects['exclude_special_offers'] and reward.get('special_reward'):
        return False
    return True


def modifier_allows_loadout_entry(entry, reward, modifier_ids):
    """Apply access restrictions to permanent starting-loadout entries."""
    effects = modifier_effects(modifier_ids)
    reward_type = getattr(entry.reward_type, 'value', entry.reward_type)
    return not (
        reward_type == 'unit_access'
        and effects['exclude_tier_3_offers']
        and entry.tier == 'tier_3'
    )


def modifier_forces_hardest_difficulty(modifier_ids):
    return bool(modifier_effects(modifier_ids)['force_hardest_difficulty'])


def modifier_mission_offer_count(
    modifier_ids, config: ShopModeConfig = SHOP_CONFIG
):
    effects = modifier_effects(modifier_ids, config)
    return max(
        1,
        min(
            config.mission_offer_count,
            config.mission_offer_count + effects['mission_offer_count_flat'],
        ),
    )


def hidden_offer_codes(run, config: ShopModeConfig = SHOP_CONFIG):
    """Choose reward-hidden offers without consuming gameplay RNG."""
    count = max(0, int(modifier_effects(
        run.modifiers, config
    )['hidden_offer_count']))
    offers = tuple(run.mission_offers)
    if not count or not offers:
        return ()
    ranked = sorted(
        offers,
        key=lambda offer: sha256(
            f'{run.seed}:{run.stage}:{run.rerolls_used}:'
            f'{offer.mission_code}:blind-choice'.encode('utf-8')
        ).digest(),
    )
    return tuple(offer.mission_code for offer in ranked[:count])
