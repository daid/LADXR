import patches.enemies
import logic.main
from logic.location import Location
from settings import Settings
from utils import Error
from locations.items import *
from entranceInfo import ENTRANCE_INFO
from patches import bingo
from patches import maze
import dungeongen.dungeongen


MULTI_CHEST_OPTIONS = [MAGIC_POWDER, BOMB, MEDICINE, RUPEES_50, RUPEES_20, RUPEES_100, RUPEES_200, RUPEES_500, SEASHELL, GEL, ARROWS_10, SINGLE_ARROW]
MULTI_CHEST_WEIGHTS = [20,           20,   20,       50,        50,        20,         10,         5,          5,        20,  10,        10]

# List of all the possible locations where we can place our starting house
start_locations = [
    "phone_d8",
    "rooster_house",
    "writes_phone",
    "castle_phone",
    "photo_house",
    "start_house",
    "prairie_right_phone",
    "banana_seller",
    "prairie_low_phone",
    "animal_phone",
]

# Blacklist entrances that need multiple items to leave
start_blacklist = [
    # multiple items
    "mamu",
    "prairie_madbatter_connector_entrance",
    "castle_jump_cave",
    "richard_house:inside",
    "d6_connecter_entrance:inside",
    "d6_connector_exit:inside",
    # excluding for bomb/feather combination needed for high exit
    "prairie_right_cave_top:inside",
    "prairie_right_cave_bottom:inside",
    "prairie_right_cave_high:inside",
    # excluding these because of the castle gate
    "castle_main_entrance",
    "castle_secret_exit",
    # problem when connectors not shuffled
    "prairie_madbatter",
]

class EntranceConnectionException(Exception):
    pass

class WorldSetup:
    def __init__(self):
        self.entrance_mapping = {k: f"{k}:inside" for k in ENTRANCE_INFO.keys()}
        self.entrance_mapping.update({f"{k}:inside": k for k in ENTRANCE_INFO.keys()})
        self.boss_mapping = list(range(9))
        self.miniboss_mapping = {
            # Main minibosses
            0: "ROLLING_BONES", 1: "HINOX", 2: "DODONGO", 3: "CUE_BALL", 4: "GHOMA", 5: "SMASHER", 6: "GRIM_CREEPER", 7: "BLAINO",
            # Color dungeon needs to be special, as always.
            "c1": "AVALAUNCH", "c2": "GIANT_BUZZ_BLOB",
            # Overworld
            "moblin_cave": "MOBLIN_KING",
            "armos_temple": "ARMOS_KNIGHT",
        }
        self.goal = "vanilla"
        self.goal_count = 8
        self.bingo_goals = None
        self.sign_maze = None
        self.multichest = RUPEES_20
        self.map = None  # Randomly generated map data
        self.dungeon_chain = None
        self.is_partial = False


    def pickEntrances(self, settings, rnd):
        if settings.overworld in {"random", "dungeonchain", "alttp"}:
            return
        if settings.overworld == "dungeondive":
            self.entrance_mapping = {"d%d" % (n): "d%d:inside" % (n) for n in range(9)}
            self.entrance_mapping.update({"d%d:inside" % (n): "d%d" % (n) for n in range(9)})
            return
        
        # In Archipelago, we also catch errors raised for unfillable layouts here, which
        # tends to be the only issue outside of a bad plando. Since that is being handled
        # at a higher level in LADXR, these retries could potentially just be removed.
        MAX_RETRIES = 5
        retries = 0
        done = False
        entrance_shuffler = EntranceShuffler(settings)
        while(not done):
            try:
                self.entrance_mapping = entrance_shuffler.shuffle_entrances(rnd, self)
                done = True
            except EntranceConnectionException as e:
                print("Failed to connect entrances, retrying")
                if retries >= MAX_RETRIES:
                    # This should only really happen with a bad entrance plando
                    raise e
            retries += 1

    def randomize(self, settings, rnd):
        if settings.boss != "default":
            values = list(range(9))
            if settings.heartcontainers:
                # Color dungeon boss does not drop a heart container so we cannot shuffle him when we
                # have heart container shuffling
                values.remove(8)
            self.boss_mapping = []
            for n in range(8 if settings.heartcontainers else 9):
                value = rnd.choice(values)
                self.boss_mapping.append(value)
                if value in (3, 6) or settings.boss == "shuffle":
                    values.remove(value)
            if settings.heartcontainers:
                self.boss_mapping += [8]
        if settings.miniboss != "default":
            values = [name for name in self.miniboss_mapping.values()]
            for key in self.miniboss_mapping.keys():
                self.miniboss_mapping[key] = rnd.choice(values)
                if settings.miniboss == 'shuffle':
                    values.remove(self.miniboss_mapping[key])

        self.goal = settings.goal
        if settings.goal in {"maze"}:
            self.goal = settings.goal
            self.sign_maze = maze.buildMaze(rnd)
        elif settings.goal == "specific":
            if settings.goalcount == 'random':
                self.goal_count = rnd.randint(1, 8)
            else:
                self.goal_count = max(1, int(settings.goalcount))
            instruments = [c for c in "12345678"]
            rnd.shuffle(instruments)
            self.goal = "=" + "".join(instruments[:self.goal_count])
        elif "-" in settings.goal and not settings.goal.startswith("bingo"):
            a, b = settings.goal.split("-")
            if a == "open":
                a = -1
            self.goal = 'instruments'
            self.goal_count = rnd.randint(int(a), int(b))
        elif settings.goal == 'instruments':
            if settings.goalcount == 'random':
                self.goal_count = rnd.randint(-1, 8)
                if self.goal_count < 0:
                    self.goal = 'open'
            else:
                self.goal_count = int(settings.goalcount)
        if self.goal in {"bingo", "bingo-double", "bingo-triple", "bingo-full"}:
            self.bingo_goals = bingo.randomizeGoals(rnd, settings)

        if settings.overworld == "dungeonchain":
            self._buildDungeonChain(settings, rnd)

        self.multichest = rnd.choices(MULTI_CHEST_OPTIONS, MULTI_CHEST_WEIGHTS)[0]

        self.pickEntrances(settings, rnd)

    def _buildDungeonChain(self, settings, rnd):
        chainlength = int(settings.dungeonchainlength)
        # Build a chain of 5 dungeons
        self.dungeon_chain = [1, 2, 3, 4, 5, 6, 7, 8]
        if rnd.randrange(0, 100) < 50:  # Reduce the chance D0 is in the chain.
            self.dungeon_chain.append(0)
        rnd.shuffle(self.dungeon_chain)
        self.dungeon_chain = self.dungeon_chain[:chainlength]
        # Check if we randomly replace one of the dungeons with a cavegen
        if rnd.randrange(0, 100) < 80:
            random_dungeon = dungeongen.dungeongen.Generator(rnd)
            random_dungeon.generate()
            dungeongen.dungeongen.dump("cave.svg", random_dungeon)
            self.dungeon_chain[rnd.randint(0, len(self.dungeon_chain) - 2)] = random_dungeon
        # Check if we want a random extra insert.
        if rnd.randrange(0, 100) < 80:
            inserts = ["shop", "mamu", "trendy", "dream", "chestcave"]
            self.dungeon_chain.insert(rnd.randint(1, 4), rnd.choice(inserts))

    def loadFromRom(self, rom):
        import patches.overworld
        if patches.overworld.isNormalOverworld(rom):
            import patches.entrances
            self.entrance_mapping = patches.entrances.readEntrances(rom)
        else:
            self.entrance_mapping = {"d%d" % (n): "d%d:inside" % (n) for n in range(9)}
            self.entrance_mapping.update({"d%d:inside" % (n): "d%d" % (n) for n in range(9)})
        self.boss_mapping = patches.enemies.readBossMapping(rom)
        self.miniboss_mapping = patches.enemies.readMiniBossMapping(rom)
        self.goal = 8 # Better then nothing
        self.dungeon_chain = [0, 1, 2, 3, 4, 5, 6, 7, 8]  # TODO Actually read this from rom


class Zone:
    """
    Represents a contiguous region of locations.
    """
    logic: "logic.main.Logic"
    locations: set[Location]
    paths: dict[str, set[str]] # indicates exits that can be reached from an entrance by traversing this zone.

    # A zone is created from only one entrance, so usually an incomplete picture. After they are all created,
    # any zones sharing a location set will be merged, and then any zones that are subsets of another will
    # be subtracted from the larger set, at which point they are a complete representation.
    def __init__(self, logic: "logic.main.Logic", all_shuffled_entrances: set[str], initial_entrance: str):
        self.logic = logic
        self.locations = set()
        entrances = set()
        self._recursive_find_contiguous(logic.world.entrances[initial_entrance].location, self.locations, entrances)
        self.paths = { initial_entrance: entrances & all_shuffled_entrances - {initial_entrance} }

    def merge(self, other) -> None:
        assert self.locations == other.locations and self.logic == other.logic
        self.paths.update(other.paths)

    def subtract(self, other) -> None:
        assert self.locations > other.locations and self.logic == other.logic
        self.locations -= other.locations

    def _recursive_find_contiguous(self, location:Location, seen_locations:set[Location], seen_entrances:set[str]) -> None:
        """
        updates seen_locations and seen_entrances based on everything reachable from the provided location
        """
        if not location or location in seen_locations:
            return
        seen_locations.add(location)
        entrances = {k for k, v in self.logic.world.entrances.items() if v.location == location}
        seen_entrances.update(entrances)
        for location, condition in location.connections:
            self._recursive_find_contiguous(location, seen_locations, seen_entrances)


class EntranceShuffler:
    settings: Settings
    inside_to_outside: bool
    keep_two_way: bool
    one_on_one: bool

    initial_entrance_mapping: dict[str, str]
    entrance_mapping: dict[str, str]
    all_entrances: set[str]
    all_shuffled_entrances: set[str]
    entrance_pools: dict[str, set[str]]

    verification_logic: "logic.main.Logic"
    logic: "logic.main.Logic"

    zones: set[Zone]
    no_path_to: set[str]
    entrance_pairs: dict[str, str]

    def __init__(self, settings, plando: dict[str, str] = {}):
        self.settings = settings
        self.inside_to_outside = settings.entranceshuffle in {"normal", "chaos"}
        self.keep_two_way = settings.entranceshuffle in {"normal", "wild"}
        self.one_on_one = settings.entranceshuffle != "madness"

        self.initial_entrance_mapping = {k: f"{k}:inside" for k in ENTRANCE_INFO.keys()}
        self.initial_entrance_mapping.update({f"{k}:inside": k for k in ENTRANCE_INFO.keys()})

        self.all_entrances = {k for k in self.initial_entrance_mapping.keys()}
        self.all_shuffled_entrances = set()
        self.entrance_pools = { "global": set() }
        self.zones = set()

        # categorize entrances into types
        entrance_type_groups: dict[str, set[str]] = {
            "dungeon": set(),
            "connector": set(),
            "single": set(),
            "dummy": set(),
            "insanity": set(),
            "water": set(),
            "trade": set(),
            "start": set(),
        }
        for k, v in ENTRANCE_INFO.items():
            if k not in self.all_entrances:
                continue
            entrance_type_groups[v.type].add(k)
            entrance_type_groups[v.type].add(f"{k}:inside")
        if self.settings.tradequest:
            entrance_type_groups["single"].update(entrance_type_groups["trade"])
        else:
            entrance_type_groups["dummy"].update(entrance_type_groups["trade"])
        del entrance_type_groups["trade"]

        # break entrances into pools based on settings
        shuffles: dict[str, str] = {
            "dungeon": self.settings.dungeonshuffle,
            "connector": self.settings.shuffleconnectors,
            "single": self.settings.shufflebasic,
            "dummy": self.settings.shufflejunk,
            "insanity": self.settings.shuffleannoying,
            "water": self.settings.shufflewater,
        }
        for type_group, scope in shuffles.items():
            if scope == "limited":
                self.entrance_pools[type_group] = entrance_type_groups[type_group]
                self.all_shuffled_entrances.update(self.entrance_pools[type_group])
            elif scope == "global":
                self.entrance_pools["global"].update(entrance_type_groups[type_group])
        if self.settings.randomstartlocation == "global":
            self.entrance_pools["global"].add("start_house")
            self.entrance_pools["global"].add("start_house:inside")
        self.all_shuffled_entrances.update(self.entrance_pools["global"])

        # create a logic before messing with entrances for verification later
        world_setup = WorldSetup()
        world_setup.entrance_mapping = self.initial_entrance_mapping
        self.verification_logic = logic.main.Logic(self.settings, world_setup=world_setup)

        # unmap entrances to be shuffled
        to_unmap = { en for pool in self.entrance_pools.values() for en in pool }
        self.initial_entrance_mapping = { k:v for k, v in self.initial_entrance_mapping.items() if k not in to_unmap }

        # apply plando
        self.initial_entrance_mapping.update(plando)
        if self.keep_two_way:
            for en, ex in plando.items():
                self.initial_entrance_mapping[ex] = en

        # create a partial logic for our disconnected state
        world_setup.entrance_mapping = self.initial_entrance_mapping
        world_setup.is_partial = True
        self.logic = logic.main.Logic(self.settings, world_setup=world_setup)

        # set up zones while categorizing some entrances that will need special handling
        has_path_to = set()
        possible_entrance_pairs = {}
        for en in self.logic.world.entrances.keys():
            zone = Zone(self.logic, self.all_shuffled_entrances, en)
            self.zones.add(zone)
            if en in self.all_shuffled_entrances and zone.paths[en]:
                has_path_to.update(zone.paths[en])
                if len(zone.paths[en]) == 1:
                    possible_entrance_pairs[en] = next(iter(zone.paths[en]))
        self.no_path_to = self.all_shuffled_entrances - has_path_to
        self.entrance_pairs = {a: b for a, b in possible_entrance_pairs.items() if possible_entrance_pairs.get(b) == a}

        # merge zones with the same location set
        zones_by_location = {}
        zones_to_remove = set()
        for zone in self.zones:
            key = frozenset(zone.locations)
            if key not in zones_by_location:
                zones_by_location[key] = zone
            else:
                zones_by_location[key].merge(zone)
                zones_to_remove.add(zone)
        self.zones -= zones_to_remove

        # subtract any subset zones from larger ones
        ordered_zones = sorted(self.zones, key=lambda zone: len(zone.locations), reverse=True)
        for i, a in enumerate(ordered_zones):
            for b in ordered_zones[i + 1:]:
                if a.locations > b.locations:
                    a.subtract(b)
        
    def shuffle_entrances(self, rnd, world_setup: WorldSetup):
        self.entrance_mapping = self.initial_entrance_mapping.copy()

        if self.settings.randomstartlocation == "limited":
            start_location = rnd.choice(start_locations)
            self.entrance_mapping["start_house"] = f"{start_location}:inside"
            self.entrance_mapping["start_house:inside"] = start_location
            self.entrance_mapping[start_location] = "start_house:inside"
            self.entrance_mapping[f"{start_location}:inside"] = "start_house"

        fill_stage = 0
        # 0: expand
        # 1: dont contract
        # 2: dead ends
        # 3: connect entrance pairs
        # 4: insert entrance pairs

        entrances_reached = set()
        self._recursive_traverse_entrances("start_house:inside", entrances_reached)
        seen_zones = {zone for zone in self.zones if entrances_reached & set(zone.paths)}
        while(len(self.entrance_mapping) < len(self.all_entrances)):
            mapped_entrances = set(self.entrance_mapping.keys())
            mapped_exits = set(self.entrance_mapping.values())
            entrances = sorted(entrances_reached - mapped_entrances)
            rnd.shuffle(entrances)
            ex: str|None = None
            # pick an entrance and exit to connect
            for en in entrances:
                exits = self._find_targets_for_entrance(en, self.one_on_one, self.inside_to_outside)

                # save entrance pairs for the end
                if fill_stage < 3:
                    exits -= set(self.entrance_pairs)

                # if half of the unmapped exits in the pool have no path to them
                # force one so we don't get stuck trying to connect two of them later
                if en != 'start_house:inside' and len((exits - mapped_exits) & self.no_path_to) * 2 >= len(exits):
                    exits &= self.no_path_to  

                # fill stage 0, strictly expand map
                # fill stage 1, anything that doesnt reduce exits is fine
                if fill_stage <= 1:
                    valid_exits = set()
                    for zone in self.zones:
                        for entrance, destinations in zone.paths.items():
                            if len(destinations - entrances_reached) >= (2 - fill_stage):
                                valid_exits.add(entrance)
                    # avoid problem starts while we're here
                    if en == 'start_house:inside':
                        valid_exits.difference_update(start_blacklist)
                    exits &= valid_exits

                # drop exits to seen zones if it doesnt empty the pool
                exits_to_seen_zones = {en for zone in seen_zones for en in set(zone.paths)}
                if exits - exits_to_seen_zones:
                    exits -= exits_to_seen_zones
                
                if fill_stage == 2:
                    exits &= self.no_path_to

                if not exits:
                    continue

                ex = rnd.choice(sorted(exits))
                if ex:
                    seen_zones.update({zone for zone in self.zones if entrances_reached & set(zone.paths)})
                    self._connect(en, ex)
                    self._recursive_traverse_entrances(ex, entrances_reached)
                    break
            if not ex: # no valid exits for any entrances, move to next fill stage
                fill_stage += 1
                if fill_stage == 4:
                    break

        if not self.inside_to_outside:
            # insert remaining entrance pairs
            entrances = sorted(self.entrance_pairs.keys())
            rnd.shuffle(entrances)
            for en in entrances:
                if en in self.entrance_mapping:
                    continue
                targets = self._find_targets_for_entrance(en, False, False)
                targets &= set(self.entrance_mapping)
                targets.discard(self.entrance_mapping['start_house:inside']) # avoid start connection
                if targets:
                    target = rnd.choice(sorted(targets))
                    self._insert(en, self.entrance_pairs[en], target)

            # if decoupled, leftover unmapped entrances can be inserted paired with itself
            if not self.keep_two_way:
                entrances = sorted(self.all_entrances - set(self.entrance_mapping) - set(self.entrance_mapping.values()))
                rnd.shuffle(entrances)
                for en in entrances:
                    targets = self._find_targets_for_entrance(en, False, False)
                    targets &= set(self.entrance_mapping)
                    targets.discard(self.entrance_mapping['start_house:inside']) # avoid start connection
                    if targets:
                        target = rnd.choice(sorted(targets))
                        self._insert(en, en, target)
        
        # verify valid mapping
        world_setup = WorldSetup()
        world_setup.entrance_mapping = self.entrance_mapping
        
        if len(self.all_shuffled_entrances - set(self.entrance_mapping)):
            raise EntranceConnectionException
        final_logic = logic.main.Logic(self.settings, world_setup=world_setup)
        valid_location_list = len(final_logic.location_list) == len(self.verification_logic.location_list)
        valid_iteminfo_list = len(final_logic.iteminfo_list) == len(self.verification_logic.iteminfo_list)
        if not valid_location_list or not valid_iteminfo_list:
            raise EntranceConnectionException

        # In Archipelago, we calculate the item pool before this point and use it to test for a valid layout
        # by front filling a small handful of locations. In this case we can keep the EntranceShuffler and
        # just rerun shuffle_entrances.
        # In LADXR we're relying on randomizer.Randomizer to retry the whole world_setup if its unfillable,
        # so we can just not bother to test for that right now.     
        
        return self.entrance_mapping

    def _connect(self, en: str, ex: str) -> None:
        self.entrance_mapping[en] = ex
        if self.keep_two_way:
            self.entrance_mapping[ex] = en

    def _insert(self, en: str, ex: str, target: str) -> None:
        target_ex = self.entrance_mapping[target]
        self._connect(target, ex)
        self._connect(en, target_ex)

    def _find_targets_for_entrance(self, en: str, one_on_one: bool, inside_to_outside: bool) -> set[str]:
        # exit must come from same pool as entrance
        targets = next(v for v in self.entrance_pools.values() if en in v).copy()
        targets.discard(en)             

        # enforce entrance rules
        if one_on_one:
            targets -= set(self.entrance_mapping.values())
        if inside_to_outside:
            targets = {t for t in targets if t.endswith(":inside") != en.endswith(":inside")}
        
        return targets

    def _recursive_traverse_entrances(self, entrance: str, seen_entrances: set[str]) -> None:
        if entrance in seen_entrances:
            return
        seen_entrances.add(entrance)
        mapped_exit = self.entrance_mapping.get(entrance, None)
        if mapped_exit:
            self._recursive_traverse_entrances(mapped_exit, seen_entrances)
        zone = next((z for z in self.zones if entrance in z.paths), None)
        if zone:
            for destination in zone.paths[entrance]:
                self._recursive_traverse_entrances(destination, seen_entrances)

