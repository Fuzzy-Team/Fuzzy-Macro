from modules.macro.game_data import (
    questCompleterCollectNames,
    questCompleterFieldNames,
    questCompleterMobNames,
)


class QuestObjectiveMixin:
    def parseQuestObjective(self, objectiveText):
        """
        Parses a raw objective text string into structured data.
        Returns dict with 'action', 'target', and 'quantity' keys.
        """
        import re

        text = objectiveText.lower().strip()

        # Fix common OCR errors
        ocr_fixes = {
            'trom': 'from',
            'completel': 'complete',
            'dippebeams': 'dipper beams',
            'stafi': 'staff',
            'gitts': 'gifts',
            'duped': 'duped',
            'glitched': 'glitched',
            'corrupting': 'corrupting',
            'repairing': 'repairing',
            'robo': 'robo',
            'obtain': 'obtain',
            'fielc': 'field',
            'pamal.ll': 'complete',
            'pumpkirpatch': 'pumpkin patch',
            'red brickfield': 'red brick field',
            'electro-magnet': 'electromagnet',
            'giveto': 'give to',
            'red-cact-rose': 'red-cactus-rose'
        }

        for ocr_error, correction in ocr_fixes.items():
            text = text.replace(ocr_error, correction)

        # Pattern: number.number.number -> number,number,number
        text = re.sub(r'(\d{1,3})\.(\d{3})\.(\d{3})', r'\1,\2,\3', text)
        # Pattern: number.number -> number,number
        text = re.sub(r'(\d{1,3})\.(\d{3})', r'\1,\2', text)

        quantity = 1
        quantity_match = re.search(r'\b(\d[\d,]*)\b', text)
        if quantity_match:
            quantity = int(quantity_match.group(1).replace(",", ""))

        patterns = [
            (r'.*\b(catch)\b.*\b(red bloom petals?)\b.*\b(in|from)\b.*\b([a-z ]+?)\b field', 'gatherpetal', r'(clover|spider|bamboo|blue flower|cactus|clover|coconut|dandelion|mountain top|mushroom|pepper|pine tree|pineapple|pumpkin|rose|spider|strawberry|stump|sunflower)'),
            (r'.*\b(catch|collect|get|gather|harvest)\b.*\b((red|blue|white|pink|green|cyan|yellow)\s+)?bloom\s+petals?\b.*\b(in|from)\b.*\b([a-z ]+?)\b field', 'gatherpetal', r'(clover|spider|bamboo|blue flower|cactus|coconut|dandelion|mountain top|mushroom|pepper|pine tree|pineapple|pumpkin|rose|strawberry|stump|sunflower)'),
            (r'.*\b(catch|chase)\b.*', 'catch', r'.*'),
            (r'.*\b(craft|make)\b.*\b(blender|ingredients)\b.*', 'craft', r'.*'),
            (r'.*\b(get|earn|achieve)\b.*\b(score|amulet)\b.*\b(challenge)\b.*', 'challenge', r'.*'),
            (r'.*\b(feed|give)\b.*\b(blueberr\w*|strawberr\w*)\b.*', 'feed', r'blueberr\w*|strawberr\w*'),
            (r'.*\b(collect|get)\b.*\b(\d+)\b.*\b(blue|red|white)\b.*\b(pollen)\b.*', 'pollen', r'blue|red|white'),
            (r'.*\b(token|ability|boost)\b.*', 'token', r'(blue|red|rage|honey).*?(boost|ability)?|.*?(boost).*?(blue|red)'),
            (r'.*\b(booster|dispenser|machine|printer|stack|clock|stocking|wreath|feast|samovar|snow|art|candle|match|storm)\b.*', 'collect', r'(booster|dispenser|machine|printer|stack|clock|stocking|wreath|feast|samovar|snow|art|candle|match|storm)'),
            (r'.*\b(kill|defeat|destroy|slay)\b.*', 'kill', r'(giant\s+ants?|army\s+ants?|fire\s+ants?|coconut\s+crabs?|mechsquitos?|scorpions?|mantises?|spiders?|beetles?|ladybugs?|rhinobeetles?|ants?|werewolves?|wolves?|king\s+beetles?|tunnel\s+bear)'),
            (r'.*\b(gather|collect|get|harvest|pick)\b.*', 'gather', r'(strawberr\w*|blue\s*flower|pine\s*tree|mushroom|rose|clover|bamboo|cactus|pumpkin|pineapple|coconut|dandelion|spider|stump|pepper|mountain\s*top|sunflower|sunflow\w*|pineappl\w*)'),
            (r'.*\b(obtain|get)\b.*', 'obtain', r'.*'),
            (r'.*\b(blueberr\w*|strawberr\w*)\b.*', 'fieldtoken', r'blueberr\w*|strawberr\w*'),
            (r'.*\b(coconut\s+crabs?|mechsquitos?|scorpions?|mantises?|spiders?|beetles?|ladybugs?|rhinobeetles?|ants?|werewolves?|wolves?|tunnel\s+bear)\b.*', 'kill', r'coconut\s+crabs?|mechsquitos?|scorpions?|mantises?|spiders?|beetles?|ladybugs?|rhinobeetles?|ants?|werewolves?|wolves?|tunnel\s+bear'),
            (r'.*', 'unknown', r'.*')
        ]

        action = None
        target = text

        for pattern, action_type, target_pattern in patterns:
            if re.search(pattern, text):
                action = action_type
                target_match = re.search(target_pattern, text)
                if target_match:
                    target = target_match.group(0).strip()
                break

        target = re.sub(r'[^\w\s]', '', target).strip()
        target = re.sub(r'\s+', '_', target)

        action_words = ['use', 'collect', 'get', 'from', 'gather', 'kill', 'defeat', 'destroy', 'feed', 'give', 'to', 'bee']
        for word in action_words:
            target = re.sub(r'\b' + word + r'\b', '', target).strip()
        # Remove numbers from target (quantities shouldn't be part of the target name)
        target = re.sub(r'\b\d+\b', '', target).strip()
        target = re.sub(r'_+', '_', target).strip('_')

        plural_to_singular = {
            'strawberries': 'strawberry',
            'blue_flowers': 'blue_flower',
            'pine_trees': 'pine_tree',
            'mushrooms': 'mushroom',
            'roses': 'rose',
            'clovers': 'clover',
            'cactuses': 'cactus',
            'cacti': 'cactus',
            'pumpkins': 'pumpkin',
            'pineapples': 'pineapple',
            'coconuts': 'coconut',
            'dandelions': 'dandelion',
            'spiders': 'spider',
            'stumps': 'stump',
            'peppers': 'pepper',
            'blueberries': 'blueberry',
            'scorpions': 'scorpion',
            'mantises': 'mantis',
            'beetles': 'beetle',
            'ladybugs': 'ladybug',
            'ants': 'ant',
            'werewolves': 'werewolf',
            'wolves': 'werewolf',
            'coconut_crabs': 'coconut_crab',
            'coconut_crab': 'coconut_crab',
            'mechsquitos': 'mechsquito',
            'mechsquito': 'mechsquito',
            'sunflowefield': 'sunflower',
            'sunflow': 'sunflower',
            'pineapplpatch': 'pineapple',
            'pineappl': 'pineapple',
            'pumpkirpatch': 'pumpkin',
            'coconucrab': 'coconut_crab',
            'coconutcrab': 'coconut_crab'
        }

        target = plural_to_singular.get(target, target)

        if action == 'collect':
            collect_mappings = {
                'blue_booster': 'blue_booster',
                'red_booster': 'red_booster',
                'mountain_booster': 'mountain_booster',
                'sticker_printer': 'sticker_printer',
                'sticker_stack': 'sticker_stack',
                'blueberry_dispenser': 'blueberry_dispenser',
                'strawberry_dispenser': 'strawberry_dispenser',
                'coconut_dispenser': 'coconut_dispenser',
                'royal_jelly_dispenser': 'royal_jelly_dispenser',
                'treat_dispenser': 'treat_dispenser',
                'ant_pass_dispenser': 'ant_pass_dispenser',
                'buy_ant_pass': 'buy_ant_pass',
                'glue_dispenser': 'glue_dispenser',
                'wealth_clock': 'wealth_clock',
                'stockings': 'stockings',
                'wreath': 'wreath',
                'feast': 'feast',
                'samovar': 'samovar',
                'snow_machine': 'snow_machine',
                'lid_art': 'lid_art',
                'candles': 'candles',
                'memory_match': 'memory_match',
                'mega_memory_match': 'mega_memory_match',
                'extreme_memory_match': 'extreme_memory_match',
                'winter_memory_match': 'winter_memory_match',
                'honey_storm': 'honeystorm'
            }
            for key in collect_mappings:
                if key.replace('_', '') in target.replace('_', ''):
                    target = key
                    break

        if action == 'feed':
            if 'blueberr' in target:
                target = 'blueberry'
            elif 'strawberr' in target:
                target = 'strawberry'

        if action == 'token':
            if 'boost' in text:
                if 'blue' in target:
                    target = 'blueboost'
                elif 'red' in target:
                    target = 'redboost'
            elif 'blue' in target and 'boost' in text:
                target = 'blueboost'
            elif 'red' in target and 'boost' in text:
                target = 'redboost'
            elif 'blue' in target:
                target = 'blue'
            elif 'red' in target:
                target = 'red'

        return {
            'action': action,
            'target': target,
            'quantity': quantity
        }

    def mapObjectiveToMacroAction(self, parsedObjective, originalText=""):
        """
        Maps a parsed objective to macro action format.
        Returns a list of action strings compatible with the existing task system.
        """
        action = parsedObjective['action']
        target = parsedObjective['target']
        quantity = parsedObjective['quantity']
        text = originalText

        if action == 'gatherpetal':
            field = None
            if target:
                field = target.replace(' ', '_').lower()
            else:
                import re
                m = re.search(r'in the ([a-z ]+?) field', text)
                if m:
                    field = m.group(1).replace(' ', '_').lower()
            if field:
                return [f"gatherpetal_{field}"]
            else:
                return []

        if 'sticker stack badge' in text.lower():
            return []  # Sticker stack badges are not collect_stack
        if 'ultimate ant annihilation' in text.lower():
            return []  # Quest title, not a task
        if 'complete' in text.lower():
            return []

        normalizedTarget = target

        if action == 'gather':
            normalizedTarget = questCompleterFieldNames.get(target, target)
        elif action == 'kill':
            normalizedTarget = questCompleterMobNames.get(target, target)
        elif action == 'collect':
            normalizedTarget = questCompleterCollectNames.get(target, target)
        elif action == 'feed':
            if 'blueberr' in target:
                normalizedTarget = 'blueberry'
            elif 'strawberr' in target:
                normalizedTarget = 'strawberry'
            elif 'sunflower' in target and 'seed' in target:
                normalizedTarget = 'sunflower_seed'
            elif 'treat' in target:
                normalizedTarget = 'treat'
            elif 'pineapple' in target:
                normalizedTarget = 'pineapple'
            elif 'moon' in target and 'charm' in target:
                normalizedTarget = 'moon_charm'
            else:
                normalizedTarget = target

        if action == 'gather':
            if 'goo' in text.lower():
                if 'red' in text.lower():
                    # "Collect X goo from red flowers" → gather from red fields
                    return ['gather_red']
                elif 'blue' in text.lower():
                    return ['gather_blue']
                elif 'stump' in text.lower():
                    return ['gather_stump']

            # Only allow valid field names for gathering
            validFields = ['pineapple', 'pumpkin', 'rose', 'cactus', 'pepper', 'strawberry', 'blue flower',
                          'sunflower', 'dandelion', 'mushroom', 'clover', 'bamboo', 'spider', 'stump',
                          'pine tree', 'mountain top', 'coconut']
            # Fallback: extract field from text when target parsing fails (e.g., pollen from field)
            import re
            field_match = re.search(
                r'\b(strawberr\w*|blue\s*flower|pine\s*tree|mushroom|rose|clover|bamboo|cactus|pumpkin|'
                r'pineappl\w*|pineapple|coconut|dandelion|spider|stump|pepper|mountain\s*top|sunflow\w*)\b',
                text.lower()
            )
            if field_match:
                field_raw = field_match.group(0).strip()
                if field_raw.startswith('strawberr'):
                    field_raw = 'strawberry'
                elif field_raw.startswith('pineappl'):
                    field_raw = 'pineapple'
                elif field_raw.startswith('sunflow'):
                    field_raw = 'sunflower'
                normalizedField = questCompleterFieldNames.get(field_raw, field_raw)
                if normalizedField in validFields:
                    return [f"gather_{normalizedField}"]
            if normalizedTarget.endswith('_field'):
                normalizedTarget = normalizedTarget[:-6]
            if normalizedTarget in validFields:
                return [f"gather_{normalizedTarget}"]
            else:
                # Skip other gather actions (tool-based, malformed, etc.)
                return []

        elif action == 'kill':
            # Filter out unsupported boss mobs
            if 'king' in text.lower() and 'beetle' in normalizedTarget:
                return ['kill_king_beetle']
            if 'tunnel_bear' in normalizedTarget:
                return ['kill_tunnel_bear']
            if 'vicious' in text.lower() and 'bee' in normalizedTarget:
                return ['stinger_hunt']
            else:
                return [f"kill_{normalizedTarget}"]

        elif action == 'collect':
            return [f"collect_{normalizedTarget}"]

        elif action == 'feed':
            # Format: feed_quantity_item (quantity is often * for unlimited)
            if quantity > 1:
                return [f"feed_{quantity}_{normalizedTarget}"]
            else:
                return [f"feed_*_{normalizedTarget}"]

        elif action == 'token':
            # Token collection is not supported - filter out
            return []

        elif action == 'pollen':
            if 'blue' in target.lower():
                return ['pollen_blue']
            elif 'red' in target.lower():
                return ['pollen_red']
            elif 'white' in target.lower():
                return ['pollen_white']
            else:
                return [f"pollen_{normalizedTarget}"]

        elif action == 'pollengoo':
            if 'blue' in target.lower():
                return ['pollengoo_blue']
            elif 'red' in target.lower():
                return ['pollengoo_red']
            else:
                return [f"pollengoo_{normalizedTarget}"]

        elif action == 'fieldtoken':
            if 'blueberry' in target.lower():
                return ['fieldtoken_blueberry']
            elif 'strawberry' in target.lower():
                return ['fieldtoken_strawberry']
            else:
                return [f"fieldtoken_{normalizedTarget}"]

        elif action == 'kill' and 'vicious' in target:
            # "Defeat X Vicious Bees" → Use stinger hunt
            return ['stinger_hunt']

        elif action == 'feed':
            if quantity > 1:
                return [f"feed_bee_{quantity}_{normalizedTarget}"]
            else:
                return [f"feed_bee_{normalizedTarget}"]

        elif action == 'gather' and 'planter' in target:
            # "Collect X Tokens from Planters" → Use planter placement
            return ['planters']

        elif action == 'craft':
            if 'ingredient' in target.lower() or 'blender' in target.lower():
                return ['craft']
            else:
                return []

        elif action == 'obtain':
            return []

        elif action == 'catch':
            return []

        elif action == 'unknown':
            return []

        else:
            task = f"{action}_{normalizedTarget}"
            if (len(task) > 50 or '_' not in task or task.count('_') > 3 or
                'complete' in task or task.startswith('token_') or
                '_with_' in task):
                return []
            return [task]
