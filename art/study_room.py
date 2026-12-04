"""The study room, piece by piece.

This file describes the room: which tile of the art pack lies where, which
animated objects of the pack stand in it, where walking is blocked, where
people can sit, where newcomers appear and from where the whiteboard is read.
It holds no art. art/write_map.py writes the map for Tiled,
art/study_room.tmj, from it, and art/pack.py packs that map for the game.
docs/DEVELOPMENT.md, section 7, has the rules that the numbers here follow.

The room is 30 x 20 tiles of 16 pixels. The floor inside the walls is columns
1 to 28, rows 3 to 18; the top wall is rows 1 and 2. A place is (column, row)
in tiles, counted from 0. A tile of a sheet is named the same way. Solid
rectangles, seats, animated objects and the whiteboard's reach are in pixels.

Every still piece stands on whole tiles: a tile layer can hold nothing else.
An animated object is a picture of its own, and may lie on any pixel.
"""

T = 16
COLUMNS, ROWS = 30, 20

# The three groups of tile layers, in the order the game draws them. The
# characters are drawn over the second. The third is drawn among them, row by
# row: a part in it covers only whoever stands behind it (sortForeground in
# frontend/src/scenes/RoomScene.ts).
GROUND = "Ground"
BELOW = "StructuresBelowActors"
ABOVE = "ForegroundAboveActors"

# The sheets of the pack that the room uses, as they lie in the pack's folder.
# write_map.py gives each a tile set of this name in the map.
INTERIORS = "1_Interiors/16x16/"
SHEETS = {
    "floors": INTERIORS + "Room_Builder_subfiles/Room_Builder_Floors_16x16.png",
    "walls": INTERIORS + "Room_Builder_subfiles/Room_Builder_Walls_16x16.png",
    "borders": INTERIORS + "Room_Builder_subfiles/Room_Builder_borders_16x16.png",
    "living": INTERIORS + "Theme_Sorter/2_LivingRoom_16x16.png",
    "bedroom": INTERIORS + "Theme_Sorter/4_Bedroom_16x16.png",
    "class": INTERIORS + "Theme_Sorter/5_Classroom_and_library_16x16.png",
    "gym": INTERIORS + "Theme_Sorter/8_Gym_16x16.png",
    "kitchen": INTERIORS + "Theme_Sorter/12_Kitchen_16x16.png",
    "basement": INTERIORS + "Theme_Sorter/14_Basement_16x16.png",
    "jail": INTERIORS + "Theme_Sorter/18_Jail_16x16.png",
    "hospital": INTERIORS + "Theme_Sorter/19_Hospital_16x16.png",
    "museum": INTERIORS + "Theme_Sorter/22_Museum.png",
    "tv": INTERIORS + "Theme_Sorter/23_Television_and_Film_Studio.png",
}
# The size of each sheet in pixels, in the version of the pack that
# docs/DEVELOPMENT.md names. In another version a place on a sheet can hold
# another picture, so write_map.py stops at a sheet of another size.
SHEET_SIZES = {
    "floors": (240, 640),
    "walls": (512, 640),
    "borders": (720, 160),
    "living": (256, 720),
    "bedroom": (256, 1712),
    "class": (256, 544),
    "gym": (256, 528),
    "kitchen": (256, 784),
    "basement": (256, 800),
    "jail": (256, 720),
    "hospital": (256, 1760),
    "museum": (256, 1952),
    "tv": (256, 224),
}

# What write_map.py reads.
# (group, column, row, sheet, sheet column, sheet row, flipped, piece), in the order they are drawn. "Piece"
# is the number that put() gave the piece the tile belongs to.
tiles = []
solids = []  # (name, x, y, width, height): rectangles that block walking
# (name, kind, pose, x, y): the point is the bottom middle of the sitting picture's frame, or the feet of a
# character that stands there and walks or punches: on a treadmill and at a punching bag.
seats = []
animated = []  # (name, x, y, plays, drawn): the point is the left top corner of the object's frame
replaced = set()  # the numbers of the pieces that an animated object shows: see animate()
pieces = 0  # how many pieces put() has stood: a piece's number is the count before it


# --- How a piece is described ---------------------------------------------
# A piece is a list of rows, and a row is a list of tiles of a sheet.


def block(sheet, column, row, width=1, height=1):
    """A piece that is a block of whole tiles on its sheet."""
    return [[(sheet, column + x, row + y, False) for x in range(width)] for y in range(height)]


def stack(sheet, *cells):
    """A piece one tile wide, built from tiles that lie apart on the sheet, top to bottom."""
    return [[(sheet, column, row, False)] for column, row in cells]


def beside(*pieces):
    """Pieces of the same height, side by side."""
    return [sum((piece[y] for piece in pieces), []) for y in range(len(pieces[0]))]


def mirrored(piece):
    """The piece flipped left to right."""
    return [[(sheet, column, row, not flipped) for sheet, column, row, flipped in reversed(line)] for line in piece]


def put(piece, column, row, group=BELOW, above=0):
    """Stands a piece with its left top tile at (column, row), and returns the piece's number.

    The first `above` rows of the piece go into ABOVE, whose rows are drawn
    over whoever stands behind them. A piece that is put later is drawn over an earlier one of
    the same group. An animated object that shows this piece takes its number:
    see animate().
    """
    global pieces
    number = pieces
    pieces += 1
    for y, line in enumerate(piece):
        for x, (sheet, sheet_column, sheet_row, flipped) in enumerate(line):
            group_of_tile = ABOVE if y < above else group
            tiles.append((group_of_tile, column + x, row + y, sheet, sheet_column, sheet_row, flipped, number))
    return number


def solid(name, x, y, width, height):
    solids.append((name, x, y, width, height))


def seat(name, kind, pose, x, y):
    seats.append((name, kind, pose, x, y))


def animate(name, x, y, plays="always", drawn="below", replaces=None):
    """Stands an animated object of the pack with the left top corner of its frame at (x, y), in pixels.

    name: the object's name in the pack: its sprite sheet is
    3_Animated_objects/16x16/spritesheets/animated_<name>.png. Or the name of
    a picture drawn for this room (DRAWN_OBJECTS in art/pack.py), or of a
    piece that art/pack.py cuts from a theme sheet (SHEET_OBJECTS there).
    plays: "always", or the name of a seat: the object then plays while
    someone has that seat, and shows its rest picture while nobody has it, or
    nothing for an object of SHOWN_ONLY_WHILE_PLAYING in art/pack.py. Or the
    whiteboard's name: the object then shows while the board holds a note.
    drawn: "below" the characters, "sorted" by its lower edge as a character
    is, or "above" the characters.
    replaces: the number of a still piece that this object shows, as put()
    returned it. write_map.py leaves that piece's tiles out, so the two never
    lie on each other. Without this line the still piece stands there again.
    """
    animated.append((name, x, y, plays, drawn))
    if replaces is not None:
        replaced.add(replaces)


# --- Floor, walls and the room's white edge -------------------------------
# A floor is a block of 3 x 2 tiles on its sheet. The plain tile is the middle
# one of the lower row; the others carry the shadow of a wall.
WOOD, GREY = (4, 12), (4, 32)
GYM_COLUMNS, GYM_ROWS = range(19, 29), range(3, 10)
for row in range(3, 19):
    for column in range(1, 29):
        if column in GYM_COLUMNS and row in GYM_ROWS:  # the gym's floor: plain grey, no shadow at its left
            put(block("floors", GREY[0] + 1, GREY[1] + (0 if row == 3 else 1)), column, row, GROUND)
            continue
        dx = 0 if column == 1 else 1  # the left column carries the shadow of the left edge
        dy = 0 if row == 3 else 1  # the first row carries the shadow of the top wall
        put(block("floors", WOOD[0] + dx, WOOD[1] + dy), column, row, GROUND)

CREAM, DARK = 6, 34  # the first of a wall's two rows on its sheet
for column in range(1, 19):  # column 18 is the wall's right end: a line between the two walls
    put(block("walls", 2 if column == 18 else 1, CREAM, 1, 2), column, 1, GROUND)
for column in range(19, 29):  # the gym's dark wall
    put(block("walls", 1, DARK, 1, 2), column, 1, GROUND)

# The white edge at the left, at the right and below. The wall's own white top
# line is the edge above.
for row in range(1, 20):
    part = 6 if row == 1 else 8 if row == 19 else 7  # a corner, or the straight part
    put(block("borders", 6, part), 0, row, GROUND)
    put(block("borders", 8, part), 29, row, GROUND)
for column in range(1, 29):
    put(block("borders", 7, 8), column, 19, GROUND)

solid("wall top", 0, 0, 480, 48)
solid("edge left", 0, 48, 16, 256)
solid("edge right", 464, 48, 16, 256)
solid("edge bottom", 0, 304, 480, 16)

# --- The pieces -------------------------------------------------------------
WINDOW = block("gym", 4, 23, 2, 2)
SERVER = block("jail", 9, 20, 1, 3)
DESK = block("hospital", 11, 35, 2, 2)
MONITOR_DARK = block("jail", 15, 16, 1, 2)  # switched off, with its keyboard
OFFICE_CHAIR = block("jail", 13, 22, 1, 2)  # blue, seen from the back
GLASS_DOOR = block("hospital", 7, 49, 2, 2)
WHITEBOARD = block("hospital", 0, 0, 2, 2)  # blank; the sheet holds the same board with notes beside it
STOVE = block("living", 14, 42, 2, 3)  # without a fire
TELEVISION = block("tv", 9, 7, 3, 2)
WALL_PLANT = block("hospital", 2, 11, 1, 3)
SOFA_FACES_RIGHT = block("basement", 5, 4, 2, 2) + block("basement", 5, 7, 2, 1) + block("basement", 5, 6, 2, 1)
SOFA_FACES_LEFT = block("basement", 3, 4, 2, 2) + block("basement", 3, 7, 2, 1) + block("basement", 3, 6, 2, 1)
SOFA_FROM_BEHIND = block("basement", 7, 10, 3, 2)
CUSHION_YELLOW = block("basement", 12, 0, 1, 2)
CUSHION_BLUE = block("basement", 13, 0, 1, 2)
MAGAZINES = block("hospital", 3, 2, 1, 2)
MIRROR = block("gym", 3, 10, 3, 2)
MIRROR_SHORT = beside(block("gym", 3, 10, 1, 2), block("gym", 5, 10, 1, 2))  # the mirror's first and last column
TREADMILL = block("gym", 10, 30, 2, 3)
BRACKET = block("gym", 14, 25)  # what a punching bag hangs from
BAG_PLAIN = stack("gym", (14, 26), (15, 26))
BAG_GOLD = stack("gym", (14, 26), (15, 30))
MAT_SAND = block("gym", 1, 29, 2, 1)
MAT_GREEN = block("gym", 1, 27, 2, 1)
BENCH = block("gym", 1, 30, 1, 3)
RACK = block("gym", 4, 25, 2, 2)
KETTLEBELL = block("gym", 15, 5)
DUMBBELL_BLUE = block("gym", 12, 4)
DUMBBELL_RED = block("gym", 13, 4)
BALL = block("gym", 2, 21, 2, 2)
BEAN_BAG = block("gym", 7, 12, 2, 2)
COFFEE_MACHINE = block("kitchen", 15, 31, 1, 2)  # the one without a cable
MUG = block("kitchen", 2, 23)
SMALL_PLANT = block("living", 12, 20, 1, 2)
BIG_PLANT = block("living", 13, 21, 2, 3)
CORNER_PLANT = block("living", 10, 0, 2, 3)
FLOOR_LAMP = stack("living", (11, 11), (11, 12), (12, 14))
LAMP_LIGHT = beside(block("bedroom", 13, 88, 2, 2), block("bedroom", 15, 88, 1, 2))  # the lamp's light on the floor
BOOK_CASE_A = block("class", 10, 16, 2, 3)
BOOK_CASE_B = block("class", 8, 16, 2, 3)
CHAIR_FACES_RIGHT = block("hospital", 8, 18, 1, 2)
CHAIR_FACES_LEFT = block("hospital", 6, 18, 1, 2)
BLUE_RUG = beside(block("basement", 9, 44, 2, 3), block("basement", 11, 44, 2, 3))


def light_rug(width):
    """The light rug, two tiles high: an end, middles, an end."""
    middles = [block("bedroom", 15, 67, 1, 2)] * (width - 2)
    return beside(block("bedroom", 13, 67, 1, 2), *middles, block("bedroom", 14, 67, 1, 2))


def low_table(width):
    """The long white low table, two tiles high. Each of its two ends is 6 pixels wide."""
    middles = [block("basement", 9, 31, 1, 2)] * (width - 2)
    return beside(block("basement", 8, 25, 1, 2), *middles, block("basement", 9, 25, 1, 2))


def counter(width):
    """The long white counter, two tiles high."""
    middles = [block("museum", 7, 108, 1, 2)] * (width - 3)
    return beside(block("museum", 3, 108, 1, 2), *middles, block("museum", 8, 108, 1, 2), block("museum", 5, 108, 1, 2))


def long_table(middles):
    """The light-wood high table, long side from top to bottom.

    Its left half, and the same tiles flipped as its right half. The table is
    22 pixels wide and lies across the middle of its two tiles, so nothing of
    16 pixels can lie in the middle of it.
    """
    half = stack("basement", (10, 23), *[(12, 24)] * middles, (10, 24), (7, 24))
    return beside(half, mirrored(half))


# --- Computers: columns 1 to 8 ----------------------------------------------
for column in (2, 4, 6):  # a band of plain windows
    put(WINDOW, column, 1)
server = put(SERVER, 8, 1)  # behind the right half of the third desk
animate("control_room_server", 8 * T, 1 * T, replaces=server)  # its lights blink

DESK_COLUMNS = (1, 4, 7)
DESK_ROWS = (4, 8)
for number, (row, column) in enumerate(((row, column) for row in DESK_ROWS for column in DESK_COLUMNS), start=1):
    put(DESK, column, row)
    put(MONITOR_DARK, column, row - 1)  # on the left half of the desk
    # While someone sits at the computer, its monitor shows a page that
    # scrolls. While nobody does, the dark monitor below shows.
    animate("control_room_facebook_scrolling", column * T, (row - 1) * T, plays=f"computer-{number}")
    put(OFFICE_CHAIR, column, row + 1, above=1)  # its back is drawn over the person who sits there
    # The person is seen from the back. The seat is taken from beside the
    # chair or from below it.
    seat(f"computer-{number}", "computer", "back", column * T + 8, row * T + 31)
# The office chair's picture ends 22 pixels below the top of its upper tile,
# and the dark monitor's picture begins 4 pixels below the top of its upper
# tile.
CHAIR_FOOT, MONITOR_TOP = 22, 4
UPPER, LOWER = DESK_ROWS
for column in DESK_COLUMNS:
    # For the left half of each desk, with its monitor and its chair, one
    # rectangle: from the wall (the upper desk) or from the top of the monitor
    # (the lower desk) down to the foot of the chair, and 3 pixels wider than
    # the chair's back at each side. A chair's back is
    # drawn over people only as far as they stand behind it (see
    # sortForeground in RoomScene.ts), so the floor right below a chair can be
    # walked on. Between the upper chair and the lower monitor lies the way
    # between the two rows of desks, 14 pixels high, from the room's middle to
    # its left wall. The right halves of the desks stand beside the
    # rectangles.
    solid("desk with monitor and chair", column * T - 1, 48, 18, (UPPER + 1) * T + CHAIR_FOOT - 48)
    lower_top = (LOWER - 1) * T + MONITOR_TOP
    solid("desk with monitor and chair", column * T - 1, lower_top, 18, (LOWER + 1) * T + CHAIR_FOOT - lower_top)
    # The last desk's rectangle also covers the foot of the server, which is 2 pixels wider than the desk.
    solid("desk, right half", column * T + 17, 48, 15 if column == 7 else 13, 36)
    solid("desk, right half", column * T + 17, 128, 13, 20)

# --- Sofas: columns 9 to 18 -------------------------------------------------
put(GLASS_DOOR, 9, 1)
# The whiteboard hangs beside the door. The blank board is a still piece, and
# its picture begins 1 pixel right of and 7 pixels below the corner of its
# first tile. The same board with notes on it lies over it, pixel on pixel,
# while the board holds a note: an animated object of one frame, which
# art/pack.py cuts from the same sheet (SHEET_OBJECTS). It plays for the
# board, whose name the rectangle at the end of this file has.
put(WHITEBOARD, 11, 1)
animate("whiteboard_notes", 11 * T + 1, 1 * T + 7, plays="board")
stove = put(STOVE, 13, 1)
television = put(TELEVISION, 16, 1)
# The stove with its fire and the television that plays stand 5 pixels lower
# than the still pieces would: under the wall's white top line.
animate("chimney_white", 13 * T, 1 * T + 5, replaces=stove)
animate("TV_reportage", 16 * T, 1 * T + 5, replaces=television)
put(WALL_PLANT, 19, 1)  # at the gym's dark wall, between the sofas and the gym
# 13 pixels high: the foot of the stove with its fire, 5 pixels lower than the
# still stove's.
solid("stove", 13 * T, 48, 32, 13)
solid("plant at the wall", 19 * T + 1, 48, 14, 9)

SOFA_ROW = 5
LEFT_SOFA, RIGHT_SOFA = 10, 17
put(light_rug(7), 11, 6, GROUND)
put(SOFA_FACES_RIGHT, LEFT_SOFA, SOFA_ROW)
put(SOFA_FACES_LEFT, RIGHT_SOFA, SOFA_ROW)
put(CUSHION_YELLOW, LEFT_SOFA, SOFA_ROW + 1)  # a cushion on the middle place of each: it is not a seat
put(CUSHION_BLUE, RIGHT_SOFA + 1, SOFA_ROW + 1)
put(low_table(5), 12, 6)
put(MAGAZINES, 13, 6)
# A cup that steams, on the low table. Sorted: its steam rises over the floor
# behind the table, and a person who stands there is drawn behind it.
animate("coffee", 15 * T, 5 * T + 5, drawn="sorted")
solid("sofa that faces right", LEFT_SOFA * T + 1, SOFA_ROW * T + 6, 22, 58)
solid("sofa that faces left", RIGHT_SOFA * T + 9, SOFA_ROW * T + 6, 22, 58)
solid("low table", 12 * T + 10, 6 * T + 6, 60, 20)
# A sofa's seat is 39 pixels deep: its rows lie 15 to 53 pixels below the top
# of the sofa's first tile. Two people fit on it 30 pixels apart: the upper
# one's picture ends 24 pixels below that top, and the lower one's 54, on the
# seat's lower edge.
seat("sofa-left-1", "sofa", "sofa-faces-right", LEFT_SOFA * T + 22, SOFA_ROW * T + 25)
seat("sofa-left-2", "sofa", "sofa-faces-right", LEFT_SOFA * T + 22, SOFA_ROW * T + 55)
seat("sofa-right-1", "sofa", "sofa-faces-left", RIGHT_SOFA * T + 10, SOFA_ROW * T + 25)
seat("sofa-right-2", "sofa", "sofa-faces-left", RIGHT_SOFA * T + 10, SOFA_ROW * T + 55)

put(SOFA_FROM_BEHIND, 13, 9, above=1)  # its upper row is drawn over the people who sit on it
# 3 pixels wider than the sofa at each side, and down to its lowest pixel.
solid("sofa seen from the back", 13 * T - 3, 9 * T, 54, 27)
# These two seats are taken from the low table's side or from the sofa's ends, not from below.
seat("sofa-back-1", "sofa", "back", 13 * T + 8, 9 * T + 8)
seat("sofa-back-2", "sofa", "back", 15 * T + 8, 9 * T + 8)

# --- Gym: columns 19 to 28, rows 1 to 9 -------------------------------------
put(MIRROR, 20, 1)
put(MIRROR, 23, 1)
put(MIRROR_SHORT, 26, 1)
# A treadmill is a seat: the person stands on its belt, seen from the back,
# and walks without leaving the place while the belt runs. The still
# treadmill is the one with a screen, as in the animated one's first picture.
for number, column in enumerate((20, 22), start=1):
    still = put(TREADMILL, column, 3)
    animate("tapis_roulant", column * T, 3 * T, plays=f"treadmill-{number}", replaces=still)
    # 34 pixels below the treadmill's top: two rows of belt and the
    # treadmill's end stay in sight below the person's feet.
    seat(f"treadmill-{number}", "treadmill", "walk-up", column * T + 16, 3 * T + 34)
solid("treadmills", 20 * T + 5, 48, 54, 41)  # one rectangle: no slot between the two

# The two bags hang at the mirrors, each from a bracket. A mat lies under each
# bag and under the place at its left. The floor right of the second bag is a
# nook 17 pixels wide. A bag is a seat too: the person stands at its left and
# punches to the right, and the bag swings. Both animated bags hang in the
# left half of their frame and swing to the right. The pack has no still tiles
# for the bag with the gold sign that swings: its sign differs a little.
BAGS = ((25, BAG_PLAIN, "punching_bag_left"), (27, BAG_GOLD, "punching_bag_left_3"))
for number, (column, bag, swinging) in enumerate(BAGS, start=1):
    put(MAT_SAND, column - 1, 4, GROUND)
    put(BRACKET, column, 2)
    still = put(bag, column, 3)
    animate(swinging, column * T, 3 * T, plays=f"punching-bag-{number}", replaces=still)
    solid("punching bag", column * T, 48, 15, 32)
    # The shoes stand on the mat's last rows. The fist ends 1 pixel from the bag
    # at rest, and 2 in the tenth of a second in which the bag starts to give.
    # Further right, the heads of three of the characters would cover the bag.
    seat(f"punching-bag-{number}", "punching-bag", "punch-right", column * T - 8, 5 * T)

put(BENCH, 20, 6)
solid("bench", 20 * T, 6 * T + 7, 16, 31)
seat("bench", "bench", "sofa-faces-right", 20 * T + 11, 6 * T + 32)
put(MAT_GREEN, 22, 7, GROUND)
# The rack with the small weights at its left, and the ball under it. One
# rectangle holds the rack, the red dumbbell and the kettlebell; the blue
# dumbbell's rectangle stands beside it. Nobody walks over a weight.
put(RACK, 27, 6)
put(DUMBBELL_RED, 26, 6)
put(KETTLEBELL, 26, 7)
put(DUMBBELL_BLUE, 25, 7)
# The ball lies 23 pixels above the counter. If it lay nearer, a character
# could slip through the corner between the two.
put(BALL, 27, 7)
solid("rack and small weights", 26 * T, 6 * T, 48, 28)
solid("dumbbell", 25 * T, 7 * T + 1, 16, 11)
solid("ball", 27 * T + 7, 7 * T + 7, 18, 18)

# --- Quiet corner: columns 19 to 28, rows 10 to 18 ---------------------------
put(counter(6), 21, 10)
put(COFFEE_MACHINE, 22, 9, above=1)  # its upper tile hides the feet of people who stand behind the counter
put(MUG, 23, 10)
put(MUG, 24, 10)
# A fish tank on the counter's right end. Sorted, so that it lies over a
# person who stands behind the counter.
animate("fishtank_orange", 25 * T, 9 * T, drawn="sorted")
solid("counter", 21 * T, 10 * T, 96, 29)
put(SMALL_PLANT, 28, 10)
put(FLOOR_LAMP, 28, 12)
solid("plant and floor lamp", 28 * T + 1, 10 * T + 2, 14, 71)  # one rectangle: no pocket between the two

put(BLUE_RUG, 22, 13, GROUND)
put(LAMP_LIGHT, 26, 13, GROUND)
# A cat on the blue rug. Nobody walks over it: its rectangle covers what the
# cat shows in all its frames (x 7 to 34 of its 48-pixel frame, its upper 15
# rows), and 3 pixels more at its right, where a character can stand beside
# it. At its left it reaches into the first bean bag's rectangle. The ways at
# its right and below it are 13 and 12 pixels: more than the feet need, so a
# character gets through without hitting an edge. Sorted, so a person who
# stands in front of it is drawn over it.
animate("cat", 22 * T + 3, 14 * T - 3, drawn="sorted")
solid("cat", 22 * T + 6, 14 * T - 3, 35, 15)
BEAN_BAGS = ((21, 13, "sofa-faces-right"), (25, 13, "sofa-faces-left"), (23, 15, "sofa-faces-right"))
for number, (column, row, pose) in enumerate(BEAN_BAGS, start=1):
    put(BEAN_BAG, column, row)
    solid("bean bag", column * T + 6, row * T + 8, 19, 17)
    seat(f"bean-bag-{number}", "bean-bag", pose, column * T + (19 if pose == "sofa-faces-right" else 13), row * T + 20)
put(BIG_PLANT, 27, 16)
solid("plant", 27 * T + 5, 16 * T + 9, 22, 39)

# --- Study tables: columns 1 to 18, rows 12 to 18 ----------------------------
TABLE_ROW = 13
for name, column in (("left", 4), ("right", 14)):
    put(long_table(2), column, TABLE_ROW)
    solid("long table", column * T + 5, TABLE_ROW * T + 1, 22, 70)
    for place, row in enumerate((TABLE_ROW, TABLE_ROW + 2)):
        put(CHAIR_FACES_RIGHT, column - 1, row)
        put(CHAIR_FACES_LEFT, column + 2, row)
        seat(f"{name}-table-{2 * place + 1}", "table", "chair-faces-right", (column - 1) * T + 11, row * T + 24)
        seat(f"{name}-table-{2 * place + 2}", "table", "chair-faces-left", (column + 2) * T + 5, row * T + 24)
        # An open book lies on the table in front of each of the two while
        # someone sits there, turned towards its reader: a picture drawn for
        # this room (DRAWN_OBJECTS in pack.py), 6 x 9 pixels. Each lies at its
        # reader's side of the table's top, which is 20 pixels wide inside its
        # outline, at the height of the reader's hands.
        animate("open_book_from_left", column * T + 6, row * T + 13, plays=f"{name}-table-{2 * place + 1}")
        animate("open_book_from_right", column * T + 20, row * T + 13, plays=f"{name}-table-{2 * place + 2}")
    # The two chairs of a side share one rectangle, which reaches to the table.
    solid("chairs that face right", (column - 1) * T + 1, TABLE_ROW * T + 10, 20, 53)
    solid("chairs that face left", (column + 1) * T + 11, TABLE_ROW * T + 10, 20, 53)

# Book cases and plants are solid over their whole picture, and down to the
# lower wall where they stand at it: nobody stands behind one.
put(BOOK_CASE_A, 8, 16)
put(BOOK_CASE_B, 10, 16)
solid("book cases", 8 * T + 2, 16 * T + 10, 59, 38)
put(CORNER_PLANT, 1, 16)
solid("plant", 1 * T + 7, 16 * T + 9, 18, 39)
put(BIG_PLANT, 18, 13)
solid("plant", 18 * T + 5, 13 * T + 9, 22, 30)
put(BIG_PLANT, 18, 16)
solid("plant", 18 * T + 5, 16 * T + 9, 22, 39)

# --- Where newcomers appear: the floor in front of the glass door and the whiteboard ---
spawn = (9 * T, 3 * T, 4 * T, 2 * T)  # x, y, width, height

# --- From where the whiteboard is read ----------------------------------------
# A rectangle of floor in front of the door and the board: columns 9 to 13,
# rows 3 and 4. Whoever stands in it can read the board and write on it: the
# game shows the hint "R" over the board then (RoomScene.ts). It holds the
# whole place for newcomers, so the hint shows the moment someone arrives. No
# seat can be taken from inside it, so the hints "E" and "R" never show
# together.
board = ("board", 9 * T, 3 * T, 5 * T, 2 * T)  # name, x, y, width, height
