"""Benennung nach Regel: "Merkmal, Handlung, Umgebung".

Beispiel: aus "12-07 Car Drive By" mit Straßenatmo wird "Car, Passing By, Streetatmo".
Die laufende Nummer davor ("10. ") vergibt erst der Import, je Zielordner.

  Merkmal   die Sache, um die es geht (Car, Door, Bird), englisch, Einzahl
  Handlung  was sie tut (Driving, Closing, Singing)
  Umgebung  wo es klingt (Streetatmo, Interior, Distant), höchstens zwei
  Rest      in Klammern, was vom Originalnamen übrig bleibt: die Besonderheit
            dieser einen Aufnahme ("'70 Chevy SS, Fast")

Dieses Modul fasst keine Datei an. Es rechnet nur.
"""
import re

from sortierung import (_KAT, _grossklein, _kategorie, _klein, _muster, herkunft, nfc, saubere_name)

# Das Merkmal je Unterkategorie.
MERKMAL = {
    "Einsatzfahrzeuge & Sirenen": "Siren", "Rennsport": "Race Car", "Hubschrauber": "Helicopter",
    "Flugzeuge": "Airplane", "Züge & Bahnen": "Train", "Schiffe & Boote": "Boat", "Motorräder": "Motorcycle",
    "LKW & Busse": "Truck", "Nutzfahrzeuge": "Utility Vehicle", "Kutschen & Fahrräder": "Carriage", "Autos": "Car",
    "Pferde": "Horse", "Vögel": "Bird", "Hunde & Katzen": "Dog", "Nutztiere": "Farm Animal", "Insekten": "Insect",
    "Wassertiere": "Sea Animal", "Reptilien & Amphibien": "Reptile", "Wildtiere": "Animal",
    "Donner & Gewitter": "Thunder", "Regen": "Rain", "Wind": "Wind", "Feuer": "Fire", "Eis & Schnee": "Ice",
    "Erde & Stein": "Rock", "Wasser": "Water", "Kinder & Babys": "Child", "Schritte": "Footsteps",
    "Menge & Applaus": "Crowd", "Körper & Essen": "Body", "Reden & Ansagen": "Speech",
    "Kleidung & Stoff": "Cloth", "Stimmen & Laute": "Voice", "Schlösser & Schlüssel": "Lock",
    "Quietschen & Knarren": "Squeak", "Schalter & Klicks": "Switch", "Fenster, Schubladen & Möbel": "Furniture",
    "Türen & Tore": "Door", "Öffnen & Schließen": "Object", "Bad & Sanitär": "Bathroom", "Küche": "Kitchen",
    "Haushaltsgeräte": "Appliance", "Uhren & Glocken": "Bell", "Garten & Hof": "Garden",
    "Papier & Kleinkram": "Object", "Telefon": "Telephone", "Büro": "Office", "Foto & Film": "Camera",
    "Funk, Radio & TV": "Radio", "Medizin & Labor": "Medical", "Alarme & Signale": "Alarm",
    "Computer & Elektronik": "Electronics", "Baustelle": "Construction", "Werkzeuge": "Tool",
    "Dampf & Druckluft": "Steam", "Elektrik": "Electricity", "Maschinen & Motoren": "Machine",
    "Explosionen": "Explosion", "Schusswaffen": "Gun", "Klingen & Rüstung": "Blade", "Schläge & Kampf": "Fight",
    "Militär": "Military", "Glas & Scherben": "Glass", "Crash & Zerstörung": "Crash",
    "Holz, Metall & Material": "Material", "Aufprall & Schläge": "Impact", "Spiele & Jahrmarkt": "Game",
    "Feste & Feiern": "Celebration", "Sport": "Sport", "Laser & Energie": "Laser",
    "Raumschiffe & Antriebe": "Spaceship", "Roboter & Interface": "Robot", "Weltraum & Fremde Welten": "Space",
    "Blut & Knochen": "Gore", "Monster & Kreaturen": "Creature", "Magie & Mythen": "Magic", "Unheimlich": "Horror",
    "Cartoon & Comedy": "Cartoon", "Whooshes & Sweeps": "Whoosh", "Hits & Stingers": "Hit",
    "Drones & Flächen": "Drone", "Synthetisch & Glitch": "Synth", "Percussion": "Percussion",
    "Gesang & Chor": "Choir", "Instrumente": "Instrument", "Jingles & Musik": "Music",
    # Atmos ohne eigenes Merkmal vorn im Namen
    "Straße & Verkehr": "Traffic", "Bahnhof, Flughafen & Hafen": "Terminal", "Arbeit & Industrie": "Industry",
    "Innenräume & Menschen": "Interior", "Raumton & Stille": "Room Tone", "Länder & Orte": "Ambience",
    "Landschaft": "Nature", "Wasser & Küste": "Water",
}

# Genauere Merkmale, wenn der Name sie nennt: (Merkmal, Unterkategorie, Stichwörter). Der erste Treffer gewinnt.
_GENAU = [
    ("Cat", "Hunde & Katzen", "cat$ cats katze katzen meow miau purr kitten kater$"),
    ("Wolf", "Wildtiere", "wolf wolves wölfe"), ("Lion", "Wildtiere", "lion$ lions löwe löwen"),
    ("Elephant", "Wildtiere", "elephant elefant"), ("Monkey", "Wildtiere", "monkey monkeys ape$ affe affen chimp gorilla"),
    ("Bear", "Wildtiere", "bear$ bears bär$ bären"), ("Bat", "Wildtiere", "bat$ bats fledermaus fledermäuse"),
    ("Bus", "LKW & Busse", "bus$ buses busse reisebus linienbus omnibus"),
    ("Tram", "Züge & Bahnen", "tram$ trams streetcar straßenbahn strassenbahn"),
    ("Subway", "Züge & Bahnen", r"subway r:u-?bahn metro$"),
    ("Steam Train", "Züge & Bahnen", r"dampflok r:steam\s?train dampfzug"),
    ("Ship", "Schiffe & Boote", "ship$ ships schiff dampfer fähre ferry kreuzfahr freighter frachter"),
    ("Bicycle", "Kutschen & Fahrräder", "bicycle bike$ bikes fahrrad"),
    ("Jet", "Flugzeuge", "jet$ jets jetliner *düsenj"), ("Tractor", "Nutzfahrzeuge", "tractor traktor trecker"),
    ("Forklift", "Nutzfahrzeuge", "forklift gabelstapler"),
    ("Police Car", "Einsatzfahrzeuge & Sirenen", "police polizei"),
    ("Ambulance", "Einsatzfahrzeuge & Sirenen", "ambulance krankenwagen rettungswagen"),
    ("Fire Engine", "Einsatzfahrzeuge & Sirenen", r"r:fire\s?(engine|truck) feuerwehr"),
    ("Clock", "Uhren & Glocken", "clock clocks uhr$ uhren wecker tick$ ticks ticking ticken watch$"),
    ("Doorbell", "Uhren & Glocken", "doorbell türklingel klingel"),
    ("Window", "Fenster, Schubladen & Möbel", "window windows fenster"),
    ("Drawer", "Fenster, Schubladen & Möbel", "drawer schublade"),
    ("Cabinet", "Fenster, Schubladen & Möbel", "cabinet cupboard schrank$ schränke closet"),
    ("Chair", "Fenster, Schubladen & Möbel", "chair stuhl stühle"),
    ("Gate", "Türen & Tore", r"gate$ gates r:[a-zäöüß]*tor(e)?\b"),
    ("Key", "Schlösser & Schlüssel", "key$ keys schlüssel keyring schlüsselbund"),
    ("Typewriter", "Büro", "typewriter schreibmaschine"), ("Printer", "Büro", "printer drucker"),
    ("Cash Register", "Büro", r"r:cash\s?register kasse$ registrierkasse"),
    ("Computer", "Computer & Elektronik", "computer pc$ laptop"),
    ("Baby", "Kinder & Babys", "baby babies säugling"),
    ("Applause", "Menge & Applaus", "applause clap$ claps clapping beifall applaus klatschen"),
    ("Laughter", "Stimmen & Laute", "laugh laughs laughter laughing lachen lacht gelächter"),
    ("Scream", "Stimmen & Laute", "scream screams schrei schreie"), ("Cough", "Stimmen & Laute", "cough husten"),
    ("Breath", "Stimmen & Laute", "breath breathing atmen atmung"),
    ("Cow", "Nutztiere", "cow$ cows kuh$ kühe cattle rind$ rinder bull$"), ("Pig", "Nutztiere", "pig$ pigs schwein schweine hog$"),
    ("Sheep", "Nutztiere", "sheep schaf schafe lamb"), ("Goat", "Nutztiere", "goat ziege ziegen"),
    ("Frog", "Reptilien & Amphibien", "frog frogs frosch frösche toad kröte"),
    ("Snake", "Reptilien & Amphibien", "snake schlange rattlesnake"),
    ("Whale", "Wassertiere", "whale whales wal$ wale"), ("Dolphin", "Wassertiere", "dolphin delphin delfin"),
    ("Bee", "Insekten", "bee$ bees biene bienen hummel"), ("Fly", "Insekten", "fly$ flies$ fliege fliegen mosquito mücke"),
    ("Cricket", "Insekten", "cricket$ crickets grille grillen cicada *zikade"),
    ("Owl", "Vögel", "owl eule"), ("Crow", "Vögel", "crow$ crows raven rabe$ raben krähe kolkrabe"),
    ("Seagull", "Vögel", "seagull gull$ gulls möwe"), ("Duck", "Vögel", "duck$ ducks ente$ enten"),
    ("Goose", "Vögel", "goose geese gans$ gänse"), ("Rooster", "Vögel", "rooster hahn$"),
    ("Chicken", "Vögel", "chicken hen$ hens huhn hühner"), ("Pigeon", "Vögel", "pigeon dove taube tauben"),
    ("Waves", "Wasser", "wave$ waves welle wellen surf$ brandung"), ("River", "Wasser", "river stream$ creek brook fluss bach$"),
    ("Waterfall", "Wasser", "waterfall wasserfall"), ("Fountain", "Wasser", "fountain brunnen"),
    ("Shotgun", "Schusswaffen", "shotgun"), ("Rifle", "Schusswaffen", "rifle gewehr"),
    ("Pistol", "Schusswaffen", "pistol pistole handgun revolver"),
    ("Machine Gun", "Schusswaffen", r"r:machine\s?gun maschinengewehr uzi"),
    ("Arrow", "Schusswaffen", "arrow arrows pfeil pfeile bow$ crossbow armbrust"),
    ("Sword", "Klingen & Rüstung", "sword swords schwert schwerter"), ("Knife", "Klingen & Rüstung", "knife knives messer"),
    ("Whip", "Klingen & Rüstung", "whip$ whips peitsche"), ("Punch", "Schläge & Kampf", "punch punches faustschlag"),
    ("Hammer", "Werkzeuge", "hammer hämmer"), ("Saw", "Werkzeuge", "saw$ saws sawing säge sägen chainsaw kettensäge"),
    ("Drill", "Werkzeuge", "drill$ drills drilling bohrer bohrmaschine bohren"),
    ("Vacuum Cleaner", "Haushaltsgeräte", "vacuum staubsauger"),
    ("Washing Machine", "Haushaltsgeräte", r"r:washing\s?machine waschmaschine"),
    ("Fan", "Haushaltsgeräte", "fan$ fans ventilator"),
    ("Toilet", "Bad & Sanitär", "toilet toilette flush klo$ wc$"), ("Shower", "Bad & Sanitär", "shower dusche"),
    ("Faucet", "Bad & Sanitär", "faucet tap$ wasserhahn"),
    ("Dishes", "Küche", "dish$ dishes geschirr teller plate$ plates besteck cutlery"),
    ("Bottle", "Küche", "bottle bottles flasche flaschen"), ("Glass", "Küche", "glas$ gläser"),
    ("Paper", "Papier & Kleinkram", "paper papier newspaper zeitung"), ("Coins", "Papier & Kleinkram", "coin coins münze münzen"),
    ("Book", "Papier & Kleinkram", "book$ books buch$ bücher"), ("Match", "Papier & Kleinkram", "match$ matches streichholz"),
    ("Projector", "Foto & Film", "projector projektor"),
    ("Elevator", "Maschinen & Motoren", "elevator aufzug fahrstuhl lift$"), ("Engine", "Maschinen & Motoren", "engine$ engines motor$ motoren"),
    ("Pump", "Maschinen & Motoren", "pump$ pumps pumpe"),
    ("Piano", "Instrumente", "piano klavier"), ("Guitar", "Instrumente", "guitar gitarre"), ("Organ", "Instrumente", "organ orgel"),
    ("Drum", "Percussion", "drum$ drums trommel schlagzeug snare"),
    ("Zombie", "Monster & Kreaturen", "zombie zombies"), ("Monster", "Monster & Kreaturen", "monster monsters"),
    ("Dinosaur", "Monster & Kreaturen", "dinosaur dino$ raptor jurassic"), ("Dragon", "Monster & Kreaturen", "dragon drache"),
    ("Robot", "Roboter & Interface", "robot robots roboter android droid"),
]
MERKMAL_GENAU = [(merkmal, unter, _muster(w)) for merkmal, unter, w in _GENAU]

# Die Handlung. Steht mehr als eine im Namen, gewinnt die, die am weitesten vorn steht.
HANDLUNG = [(h, _muster(w, ganz=True)) for h, w in [
    ("Passing By", r"r:pass(es|ing)?\s?by r:drive(s)?\s?by r:fly(s|ing)?\s?by flyby vorbeifahrt vorbeifahren vorbeiflug~ "
                   r"r:fährt\s?vorbei by$ vorbei$ r:links\snach\srechts r:left\sto\sright vorüber past$"),
    ("Starting", r"start$ starts starting r:start\s?up anlassen startet starten gestartet ignition anwerfen"),
    ("Stopping", "stop$ stops stopping hält$ anhalten bremsen bremst brake brakes braking skid halt$ abstellen"),
    ("Idling", "idle idles idling leerlauf standgas"),
    ("Revving", "rev$ revs revving accelerat~ beschleunig~ gasgeben vollgas"),
    ("Arriving", r"arrive arrives arriving approach approaches r:pulls?\s?(up|in) r:kommt\s?(heran|an) ankunft einfahrt einfahren"),
    ("Departing", r"depart departs departing r:pulls?\s?(away|out) abfahrt r:fährt\s?(ab|weg|los) ausfahrt leaving losfahren anfahren wegfahren abfahren"),
    ("Taking Off", r"takeoff r:tak(e|es|ing)\s?off abheben"), ("Landing", "landing lands landung landet"),
    ("Hovering", "hover hovers hovering schwebt"),
    ("Flying", "flying flight fliegt fliegen flug$ overhead überflug"),
    ("Driving", r"drive drives driving driven fährt fahrt$ fahren fahrend mitfahrt cruising onboard r:on\s?board unterwegs steady$"),
    ("Sailing", "sailing segeln segelt"), ("Honking", "honk honks honking hupe hupt hupen"),
    ("Opening", "open$ opens opened opening öffnen öffnet aufmachen aufschließen aufgehen"),
    ("Closing", "close$ closes closed closing shut$ schließen schließt zumachen zuschlagen zuwerfen"),
    ("Slamming", "slam$ slams slamming zuknallen"), ("Knocking", "knock knocks knocking klopfen klopft"),
    ("Locking", "locking unlock unlocking abschließen verriegel~"),
    ("Ringing", "ring$ rings ringing klingelt klingeln läuten läutet schellen"),
    ("Ticking", "tick$ ticks ticking ticken tickt"),
    ("Barking", "bark$ barks barking bellen bellt"), ("Growling", "growl growls growling snarl knurren knurrt"),
    ("Roaring", "roar$ roars roaring brüllen brüllt"), ("Howling", "howl howls howling heulen heult"),
    ("Singing", "sing$ sings singing song$ chirp chirps chirping tweet zwitscher~ gesang singt singen"),
    ("Calling", "call$ calls calling ruf$ rufe ruft rufen"), ("Galloping", "gallop gallops galloping galopp"),
    ("Trotting", "trot$ trots trotting trab"), ("Walking", "walk$ walks walking gehen$ geht$"),
    ("Running", "run$ runs running rennen rennt laufen$ läuft"), ("Jumping", "jump jumps jumping springen springt"),
    ("Falling", "fall$ falls falling fällt fallen$ drop$ drops dropped dropping herunterfallen"),
    ("Breaking", "break$ breaks breaking broken shatter smash zerbrech~ zerspring~ bricht brechen splitter~"),
    ("Crashing", "crash crashes crashing collision zusammenstoß unfall"),
    ("Exploding", "explode explodes exploding detonat~ sprengung"),
    ("Firing", "fire$ fires fired firing shot$ shots shoot schuss schüsse schießen feuert"),
    ("Reloading", "reload reloading nachladen durchladen cock$ cocking"),
    ("Hitting", "hit$ hits hitting schlag$ schläge schlägt"),
    ("Pouring", "pour$ pours pouring gießen eingießen schütten"), ("Dripping", "drip$ drips dripping tropft tropfen"),
    ("Splashing", "splash splashes splashing platsch~ spritz~"),
    ("Flowing", "flow$ flows flowing fließt fließen rauschen rauscht"),
    ("Bubbling", "bubble bubbles bubbling blubber~ sprudel~"),
    ("Burning", "burn$ burns burning brennt brennen crackle crackling knistern"),
    ("Blowing", "blow$ blows blowing weht bläst"), ("Laughing", "laugh laughs laughing lachen lacht"),
    ("Crying", "crying cries weinen weint sob$ schluchz~"),
    ("Screaming", "scream screams screaming schreien schreit yell yells yelling shout shouts shouting"),
    ("Talking", "talk talks talking speak speaking sprechen spricht chatter unterhaltung conversation walla gemurmel"),
    ("Cheering", "cheer cheers cheering jubel jubeln"),
    ("Applauding", "applause applaud clap$ claps clapping klatschen beifall applaus"),
    ("Coughing", "cough coughs coughing husten"), ("Breathing", "breath breathing atmen atmet"),
    ("Eating", "eat$ eating chew kauen essen$"), ("Drinking", "drink$ drinking trinken slurp"),
    ("Typing", "type$ typing tippen tippt"), ("Writing", "write writing schreiben schreibt"),
    ("Cutting", "cut$ cuts cutting schneiden schneidet"), ("Sawing", "sawing sägen sägt"),
    ("Drilling", "drilling bohren bohrt"), ("Hammering", "hammering hämmern hämmert"),
    ("Beeping", "beep beeps beeping piep~ piepen piept"),
    ("Buzzing", "buzz$ buzzes buzzing summen summt brummen brummt"), ("Humming", "hum$ hums humming"),
    ("Squeaking", "squeak squeaks squeaking creak creaks creaking quietsch~ knarr~"),
    ("Rattling", "rattle rattles rattling klappern klappert rappel~"),
    ("Switching On", r"r:(switch|turn)(es|ed|ing)?\s?on einschalten anschalten r:power\s?up"),
    ("Switching Off", r"r:(switch|turn)(es|ed|ing)?\s?off ausschalten abschalten r:power\s?down r:shut\s?(off|down)"),
    ("Operating", r"r:in\sbetrieb läuft$ r:in\soperation operating"), ("Playing", "play$ plays playing spielt spielen"),
    ("Marching", "march$ marching marschieren"), ("Swimming", "swim$ swimming schwimmen"),
    ("Digging", "dig$ digging graben$"), ("Sweeping", "sweeping fegen kehren"),
    ("Scraping", "scrape scraping schaben kratzen"), ("Rolling", "roll$ rolls rolling rollt rollen"),
    ("Ripping", "rip$ tear$ tearing reißen zerreißen"),
]]

# Die Umgebung, höchstens zwei.
UMGEBUNG = [(u, _muster(w, ganz=True)) for u, w in [
    ("Streetatmo", "street streets straße strasse traffic verkehr straßenatmo streetatmo"),
    ("City", "city stadt$ urban downtown innenstadt"),
    ("Interior", "int$ interior innen inside indoor indoors innenraum"),
    ("Exterior", "ext$ exterior außen aussen outside outdoor outdoors draußen"),
    ("Distant", r"distant distance entfernt entfernung fern$ far$ r:in\sder\sferne"),
    ("Close", r"r:close-?up nah$ nahaufnahme r:close\sperspective close$"),
    ("Station", "station bahnhof bahnsteig"), ("Airport", "airport flughafen"), ("Harbour", "harbour harbor hafen"),
    ("Forest", "forest wald woods jungle dschungel"), ("Countryside", "countryside rural ländlich land$ farm bauernhof"),
    ("Night", "night nacht nachts"), ("Crowd", "crowd menge publikum"), ("Room", "room$ raum$ zimmer"),
    ("Hall", "hall$ halle saal$"),
]]
# Handlungen, die das Merkmal schon sagt ("Applause, Applauding")
DOPPELT = {("Applause", "Applauding"), ("Laughter", "Laughing"), ("Scream", "Screaming"), ("Breath", "Breathing"),
           ("Cough", "Coughing"), ("Footsteps", "Walking"), ("Fight", "Hitting"), ("Explosion", "Exploding"),
           ("Crash", "Crashing"), ("Gun", "Firing")}
# "close" heißt bei Türen "schließen", sonst meist "nah aufgenommen"
SCHLIESSBAR = {"Türen & Mechanik", "Haushalt"}
_ZUM_SCHLIESSEN = _muster("door doors tür türen lid deckel window fenster gate hatch trunk hood kofferraum "
                          "motorhaube drawer schublade case box$ klappe", ganz=True)
# Allgemeine Wörter je Merkmal, die im Rest nichts Neues sagen
ALLGEMEIN = {
    "Car": "car cars auto autos automobile automobil pkw", "Bird": "bird birds vogel vögel",
    "Door": "door doors tür türen", "Train": "train trains zug züge", "Airplane": "airplane airplanes plane planes "
    "aircraft flugzeug flugzeuge", "Dog": "dog dogs hund hunde", "Horse": "horse horses pferd pferde",
    "Truck": "truck trucks lkw", "Boat": "boat boats boot boote", "Helicopter": "helicopter helicopters hubschrauber",
    "Motorcycle": "motorcycle motorcycles motorrad", "Gun": "gun guns", "Water": "water wasser", "Rain": "rain regen",
    "Wind": "wind", "Fire": "fire feuer", "Thunder": "thunder donner", "Crowd": "crowd crowds menge",
    "Voice": "voice voices stimme stimmen", "Footsteps": "footstep footsteps schritte", "Telephone": "telephone phone telefon",
    "Bell": "bell bells glocke glocken", "Machine": "machine machines maschine maschinen", "Tool": "tool tools werkzeug",
    "Explosion": "explosion explosions", "Impact": "impact impacts", "Glass": "glass glas", "Music": "music musik",
    "Alarm": "alarm alarms", "Switch": "switch switches schalter", "Animal": "animal animals tier tiere",
    "Traffic": "traffic verkehr", "Cartoon": "cartoon cartoons", "Siren": "siren sirens sirene", "Whoosh": "whoosh",
    "Drone": "drone drones", "Synth": "synth synthesizer", "Insect": "insect insects insekt insekten",
    "Ambience": "ambience ambiance atmo atmosphere atmosphäre", "Kitchen": "kitchen küche", "Office": "office büro",
    "Radio": "radio", "Camera": "camera kamera", "Electronics": "electronic electronics", "Sport": "sport sports",
    "Creature": "creature creatures", "Spaceship": "spaceship raumschiff", "Laser": "laser", "Robot": "robot roboter",
    "Percussion": "percussion", "Instrument": "instrument", "Game": "game games spiel", "Rock": "rock rocks stein steine",
    "Ice": "ice eis", "Steam": "steam dampf", "Electricity": "electric electricity", "Blade": "blade", "Fight": "fight",
    "Military": "military militär", "Crash": "crash", "Speech": "speech rede", "Child": "child children kinder kind",
    "Cloth": "cloth clothes clothing", "Lock": "lock locks schloss", "Squeak": "squeak", "Furniture": "furniture möbel",
    "Bathroom": "bathroom bad", "Appliance": "appliance", "Garden": "garden garten", "Medical": "medical",
    "Construction": "construction baustelle", "Material": "material", "Celebration": "celebration", "Space": "space",
    "Gore": "gore", "Magic": "magic", "Horror": "horror", "Hit": "hit hits", "Choir": "choir chor",
    "Nature": "nature natur", "Interior": "interior", "Industry": "industry industrie", "Terminal": "terminal",
}
_allgemein_muster = {}


def _allgemein(merkmal):
    """Die allgemeinen Wörter für ein Merkmal, dazu die Stichwörter eines genaueren Merkmals ("Clock")."""
    if merkmal not in _allgemein_muster:
        woerter = ALLGEMEIN.get(merkmal, merkmal.lower() + " " + merkmal.lower() + "s")
        woerter += "".join(" " + w for m, _, w in _GENAU if m == merkmal)
        _allgemein_muster[merkmal] = _muster(woerter, ganz=False) if any(m == merkmal for m, _, _ in _GENAU) \
            else _muster(woerter, ganz=True)
    return _allgemein_muster[merkmal]

_FUELLWORT = re.compile(r"\b(the|a|an|and|und|mit|with|of|von|in|im|on|auf|to|at|der|die|das|ein|eine|x\d+|\dx)\b", re.I)


def regelname(name, sache, haupt, unter, sicher=True, teile=None):
    """Baut "Merkmal, Handlung, Umgebung (Rest)" aus einem gesäuberten Namen.

    `sache` ist die Sach-Kategorie des Namens als (haupt, unter) oder None.
    """
    text = _klein(name)
    unter_sache = (sache or (haupt, unter))[1]
    merkmal = next((m for m, u, muster in MERKMAL_GENAU if u == unter_sache and muster.search(text)), None)
    merkmal = merkmal or MERKMAL.get(unter_sache) or ("Ambience" if haupt in ("Urban", "Natur") else unter or haupt)
    if not sicher and not sache and haupt in ("Urban", "Natur"):
        merkmal = "Ambience"  # nur der Ordner sagt, wohin: dann kein Merkmal behaupten, das der Name nicht nennt

    verbraucht = []
    handlung, treffer = None, None
    for h, muster in HANDLUNG:
        m = muster.search(text)
        if m and h == "Closing" and text[m[0]:m[1]] == "close" and "open" not in text \
                and (sache or (haupt, unter))[0] not in SCHLIESSBAR and not _ZUM_SCHLIESSEN.search(text):
            continue
        if m and (merkmal, h) not in DOPPELT and (treffer is None or m[0] < treffer[0]):
            handlung, treffer = h, m
    if treffer:
        verbraucht.append(treffer)
    umgebung = []
    for u, muster in UMGEBUNG:
        m = muster.search(text)
        if u == "Close" and handlung == "Closing":
            continue
        doppelt = u == merkmal or (merkmal, u) in (("Traffic", "Streetatmo"), ("Interior", "Room"), ("Terminal", "Station"))
        if m and len(umgebung) < 2 and not doppelt:
            umgebung.append(u)
            verbraucht.append(m)

    # Rest: der Originalname ohne das, was schon in Merkmal, Handlung und Umgebung steckt
    # Aus dem Rest fällt nur das allgemeine Wort für das Merkmal ("car", "bird"). Das Besondere
    # bleibt stehen: die Vogelart, das Automodell.
    verbraucht += list(_allgemein(merkmal).spannen(text))
    rest = list(re.sub(r"\s+", " ", re.sub(r"[_/\\]+", " ", nfc(name))).strip())
    if len(rest) == len(text):  # nur dann stimmen die Positionen überein
        for a, b in verbraucht:
            while b < len(rest) and rest[b].isalpha():  # angefangenes Wort ganz entfernen ("door" in "doors")
                b += 1
            for i in range(a, min(b, len(rest))):
                rest[i] = " "
    rest = _FUELLWORT.sub(" ", "".join(rest))
    for _ in range(3):
        rest = re.sub(r"\(\s*\)", " ", rest)                         # leere Klammern
        rest = re.sub(r"([,;:–-])\s*(?=[,;:–-])", " ", rest)         # doppelte Trenner
        rest = re.sub(r"\s+", " ", rest)
        rest = re.sub(r"^[\s,;:.&–-]+|[\s,;:.&–-]+$", "", rest)
    rest = re.sub(r"\s+([,;:])", r"\1", rest)

    if teile is not None:  # die Bausteine einzeln, für Tags
        teile.update(merkmal=merkmal, handlung=handlung or "", umgebung=list(umgebung))
    fertig = ", ".join([merkmal] + ([handlung] if handlung else []) + ([" ".join(umgebung)] if umgebung else []))
    if len(re.sub(r"[\W\d_]", "", rest)) >= 3:
        fertig += f" ({schliesse_klammern(rest[:70].strip())})"
    return fertig


def schliesse_klammern(text):
    """Gekappte Namen enden oft mitten in einer Klammer: offene schließen, überzählige ")" streichen."""
    offen, zeichen = 0, []
    for c in text:
        if c == "(":
            offen += 1
        elif c == ")":
            if not offen:
                continue
            offen -= 1
        zeichen.append(c)
    return "".join(zeichen) + ")" * offen


def einordnen(dateiname, quellpfad="", titel="", album="", genre="", nummeriert=True, katalogname=""):
    """Alles zusammen für eine Datei.

    `katalogname` ist ein Name aus einem Katalog des Herstellers, falls einer gefunden wurde.
    Gibt Zielordner, Namen nach Regel, gesäuberten Originalnamen und die Stütze der Zuordnung zurück.
    """
    original, art = saubere_name(dateiname, titel, nummeriert, album or quellpfad.rsplit("/", 1)[-1])
    if katalogname:
        original, art = _grossklein(nfc(katalogname).strip())[:140], "katalog"
    haupt, unter, stuetze, sache = _kategorie(original if art != "ohne_namen" else "", quellpfad)
    teile = {"merkmal": "", "handlung": "", "umgebung": []}
    if stuetze == "keine":
        name = original
    elif art == "ohne_namen":
        teile["merkmal"] = MERKMAL.get(unter) or ""
        name = f"{teile['merkmal'] or unter or haupt} ({original})"
    else:
        name = regelname(original, sache, haupt, unter, sicher=stuetze == "name", teile=teile)
    return {"name": schliesse_klammern(name), "original": original, "namensart": art, "haupt": haupt, "unter": unter,
            "stuetze": stuetze, "tags": herkunft(quellpfad, genre), **teile}
