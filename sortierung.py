"""Einsortierung für Soundeffekte: Name säubern, Kategorie bestimmen.

Die Maschine liest nur Text: den Dateinamen, den eingebetteten Titel und die
Ordner, in denen die Datei im Quellarchiv liegt. Daraus entstehen

  - ein lesbarer Name (ohne Tracknummern, Abschneide-Codes und Unterstriche),
  - ein Zielordner aus Hauptkategorie und Unterkategorie,
  - eine Begründung, worauf sich die Zuordnung stützt.

Die Zuordnung stützt sich der Reihe nach auf:
  "name"     Stichwörter im Namen. Das Thema am Anfang zählt am meisten.
  "ordner"   Der Name sagt nichts, aber der Quellordner (CD, Thema) tut es.
  "sammlung" Nur die Sammlung selbst legt die Kategorie fest.
  "keine"    Nichts davon: Die Datei kommt nach Experimentell.

Dieses Modul fasst keine Datei an. Es rechnet nur.
"""
import functools
import json
import os
import re
import unicodedata
from pathlib import Path

EXPERIMENTELL = ("Experimentell", "")

# Stichwörter je Kategorie, Englisch und Deutsch gemischt, klein geschrieben.
#   wort     trifft am Wortanfang ("door" trifft "doors", aber nicht "indoor")
#   *wort    trifft überall im Wort ("*tür" trifft "schranktür")
#   wort$    trifft nur das ganze Wort ("cat$" trifft nicht "cathedral")
#   r:...    ein regulärer Ausdruck, wie er ist
# Die Reihenfolge entscheidet bei Gleichstand: weiter oben gewinnt.
KATEGORIEN = [
    ("Fahrzeuge", "Einsatzfahrzeuge & Sirenen", "siren sirene martinshorn ambulance krankenwagen police polizei "
     "r:fire\\s?(engine|truck) feuerwehrauto feuerwehr rettungswagen emergency$ notarzt"),
    ("Fahrzeuge", "Rennsport", "race$ races racing rennen rennwagen formula formel nascar rally rallye dragster "
     "r:go[-\\s]?kart r:pit\\s?stop speedway"),
    ("Fahrzeuge", "Hubschrauber", "helicopter chopper hubschrauber heli$ helikopter"),
    ("Fahrzeuge", "Flugzeuge", "airplane aeroplane plane$ planes aircraft jet$ jets jetliner biplane propeller "
     "r:prop\\s?plane cessna boeing airbus r:dc-?\\d r:7[0-9]7 bomber fighter flugzeug *düsenj airliner glider "
     "segelflug luftfahrt luftverkehr aviation takeoff r:take\\s?off$ landing landung cockpit r:b-?\\d\\d? "
     "zeppelin blimp starfighter jetstart parachute fallschirm"),
    ("Fahrzeuge", "Züge & Bahnen", "train$ trains locomotive railroad railway subway tram$ trams streetcar metro$ "
     "amtrak zug$ züge zuges *bahn$ eisenbahn lok$ lokomotive dampflok r:u-?bahn r:s-?bahn straßenbahn strassenbahn "
     "draisine bahnhof bahnsteig rangier güterzug *eisenbahn underground shunting r:steam\\s?train schienen monorail caboose "
     "r:freight\\s?car intercity waggon"),
    ("Fahrzeuge", "Schiffe & Boote", "ship$ ships boat boats ferry yacht sailboat motorboat canoe kayak rowboat "
     "tugboat schiff boot$ boote fähre barkasse kutter dampfer segelboot segelschiff ruderboot foghorn nebelhorn "
     "submarine r:u-?boot kreuzfahr outboard außenborder speedboat marine$ schiffahrt schifffahrt steamboat "
     "hovercraft gondola gondel freighter frachter tanker$ fischerboot hafenrundfahrt jetski r:jet\\s?ski sonar"),
    ("Fahrzeuge", "Motorräder", "motorcycle motorbike harley moped scooter r:dirt\\s?bike motorrad mofa vespa "
     "snowmobile atv$ quad$ motocross motorroller"),
    ("Fahrzeuge", "LKW & Busse", "truck trucks lorry bus$ buses busse lkw laster lastwagen r:18\\s?wheeler semi$ "
     "r:tractor\\s?trailer r:garbage\\s?truck müllwagen müllauto reisebus linienbus omnibus r:dump\\s?truck kipper "
     "tieflader sattelschlepper"),
    ("Fahrzeuge", "Nutzfahrzeuge", "tractor traktor trecker forklift gabelstapler r:golf\\s?cart mähdrescher "
     "combine$ harvester snowplow schneepflug kehrmaschine r:street\\s?sweeper zamboni"),
    ("Fahrzeuge", "Kutschen & Fahrräder", "carriage kutsche cart$ karren wagon$ stagecoach rickshaw rikscha "
     "bicycle bike$ bikes fahrrad skateboard r:roller\\s?skat rollschuh inline sleigh schlitten tricycle "
     "handkarren pferdewagen"),
    ("Fahrzeuge", "Autos", "car$ cars auto$ autos automobile automobil sedan coupe jeep van$ limousine taxi cab$ "
     "pickup vw$ volkswagen ford chevy chevrolet toyota porsche ferrari lamborghini saab honda mustang lincoln "
     "olds pontiac peugeot mercedes bmw opel volvo trabant trabbi pkw tire tires tyre skid reifen hupe autohupe "
     "r:car\\s?horn windshield wiper scheibenwischer anlasser ignition motorhaube kofferraum corolla cadillac "
     "buick dodge r:grand\\s?am escort audi fiat renault citroen käfer golf$ landrover r:land\\s?rover hatchback "
     "r:station\\s?wagon cabrio convertible *autotür wagentür handbremse blinker gangschaltung auspuff backfire "
     "fehlzündung carwash waschanlage tankstelle r:gas\\s?station "
     "royce benz$ gmc$ dkw$ autowaschanlage exhaust passenger dunebuggy r:dune\\s?buggy seatbelt r:seat\\s?belt sportwagen"),

    ("Tiere", "Pferde", "horse horses pferd pferde hoof hooves gallop trot whinny neigh stallion mare$ pony hufe "
     "hufschlag wiehern galopp trab reiter donkey esel mule maultier"),
    ("Tiere", "Vögel", "bird birds vogel vögel crow$ crows raven owl eagle hawk seagull gull$ gulls duck$ ducks "
     "goose geese swan chicken rooster hen$ hens pigeon dove sparrow parrot woodpecker nightingale cuckoo crane$ "
     "amsel drossel fink$ meise specht kuckuck rabe$ raben krähe elster eule möwe ente$ enten gans$ gänse schwan "
     "schwäne hahn$ huhn hühner taube tauben lerche nachtigall *bussard falke adler storch reiher *häher dohle "
     "kolkrabe vogelstimmen birdsong chirp tweet zwitscher blackbird robin$ thrush warbler finch lark$ heron "
     "pelican penguin pinguin flamingo peacock pfau vulture geier kranich spatz star$ starling swallow$ schwalbe "
     "flycatcher longspur kingbird cardinal austernfänger segulls kiebitz rotkehlchen zaunkönig papagei kakadu cockatoo macaw toucan tukan loon kookaburra canary "
     "kanarienvogel quail wachtel pheasant fasan rebhuhn truthahn r:turkey\\s?gobbl gobble höckerschw bläßg "
     "bläßh teichhuhn singvögel waldvögel wren jay$ magpie oriole grouse ostrich emu$ albatross cormorant kormoran"),
    ("Tiere", "Hunde & Katzen", "dog$ dogs hund$ hunde bark$ barks barking bellen bellt puppy welpe cat$ cats "
     "katze katzen meow miau purr schnurr kitten kätzchen kater$ dackel schäferhund poodle pudel terrier "
     "r:german\\s?shepherd rottweiler doberman bulldog chihuahua collie"),
    ("Tiere", "Nutztiere", "cow$ cows cattle kuh$ kühe rind$ rinder bull$ bulls calf kalb pig$ pigs hog$ hogs "
     "schwein schweine sheep lamb schaf schafe goat ziege ziegen r:farm\\s?animal barn$ kuhstall moo$ oink melkmaschine melken milking "
     "livestock ochse ferkel piglet"),
    ("Tiere", "Insekten", "insect insects bee$ bees fly$ flies$ mosquito wasp hornet cricket$ crickets cicada "
     "grasshopper beetle insekt insekten biene bienen fliege fliegen mücke mücken wespe wespen grille grillen "
     "*zikade heuschrecke hummel swarm$ schwarm locust hornisse bumblebee housefly"),
    ("Tiere", "Wassertiere", "whale whales dolphin fish$ seal$ seals r:sea\\s?lion wal$ wale delphin delfin "
     "fisch$ fische robbe seelöwe orca killerwal narwal aquatic shark hai$ walross walrus humpback buckelwal"),
    ("Tiere", "Reptilien & Amphibien", "frog frogs toad snake rattlesnake crocodile alligator lizard turtle "
     "frosch frösche kröte schlange krokodil reptile reptil amphibian amphibien unke gecko cobra python$ "
     "bullfrog ochsenfrosch"),
    ("Tiere", "Wildtiere", "lion$ lions tiger bear$ bears elephant monkey monkeys ape$ apes chimp gorilla wolf "
     "wolves wölfe fox$ deer elk$ moose hyena leopard panther jaguar$ cougar rhino hippo giraffe zebra camel "
     "kangaroo bat$ bats primate löwe löwen bär$ bären elefant affe affen fuchs hirsch reh$ wildschwein boar "
     "kamel fledermaus fledermäuse squirrel eichhörnchen rabbit hase kaninchen mouse$ mice rat$ rats maus mäuse "
     "ratte ratten raccoon waschbär beaver biber otter coyote kojote lynx luchs buffalo bison antelope gazelle "
     "baboon pavian lemur mammal säugetier howl heulen orangutan gibbon macaque sloth warthog wildebeest gnu "
     "llama lama$ koala tasmanian badger dachs hedgehog igel marder weasel wiesel ferret mole$ skunk porcupine "
     "armadillo anteater tapir cheetah gepard puma ocelot bobcat mongoose meerkat jackal schakal dingo reindeer "
     "rentier caribou impala"),

    ("Natur", "Donner & Gewitter", "thunder donner gewitter lightning thunderstorm thunderclap "
     "donnergrollen donnerschlag blitzschlag"),
    ("Natur", "Regen", "rain$ rains rainy raining rainfall regen regnet drizzle downpour raindrop "
     "niesel regenschauer hail hagel regentropfen platzregen"),
    ("Natur", "Wind", "wind$ winds windy gust breeze gale hurricane tornado sturm$ stürm böe blizzard "
     "windig orkan windstoß brise cyclone twister typhoon schneesturm sandsturm sandstorm"),
    ("Natur", "Feuer", "fire$ fires flame flames burn$ burning blaze campfire fireplace bonfire feuer$ "
     "flamme flammen brennen brennt lagerfeuer kamin kaminfeuer fackel brand$ waldbrand wildfire inferno "
     "r:forest\\s?fire embers glut"),
    ("Natur", "Eis & Schnee", "ice$ icy snow eis$ schnee glacier gletscher eisberg iceberg avalanche "
     "lawine frost icicle eiszapfen snowball schneeball hailstone"),
    ("Natur", "Erde & Stein", "earthquake erdbeben rock$ rocks rockslide stone$ stones boulder "
     "landslide gravel sand$ dirt mud$ stein steine fels$ felsen geröll kies erdrutsch schlamm lava volcano "
     "vulkan steinschlag pebble kiesel quake"),
    ("Natur", "Wasser", "water$ waters wasser river stream$ creek brook waterfall wave$ waves ocean sea$ "
     "surf$ lake pond splash drip bubble bubbles fountain fluss bach$ wasserfall welle wellen meer$ brandung "
     "see$ teich plätscher tropf blubber brunnen gurgle underwater unterwasser flood flut rapids stromschnelle "
     "pour$ pours pouring sprudeln brodeln aquarium geyser geysir r:hot\\s?spring quelle trickle rinnsal dripping dribble spritz gewässer wasserrauschen"),

    ("Menschen", "Kinder & Babys", "baby babies child children kids kid$ toddler infant kinder kind$ säugling "
     "playground spielplatz schoolyard schulhof kindergarten schulkinder kleinkind"),
    ("Menschen", "Schritte", "footstep footsteps walking walk$ walks steps$ stairs schritt schritte gehen$ "
     "treppe treppen heels boots barefoot barfuß sneakers shuffle jog$ jogging tiptoe r:foot\\s?steps stiefel "
     "absätze fußschritte laufen$ rennen$ stomp stampf marching$ marschieren sandals clogs slippers pantoffel"),
    ("Menschen", "Menge & Applaus", "crowd crowds applause clap$ claps clapping cheer cheers cheering audience "
     "boo$ booing chant$ chanting riot mob$ walla r:hum\\s?of\\s?voices publikum beifall applaus klatschen "
     "jubel menge menschenmenge stimmengewirr demonstration sprechchor saal$ fans spectators zuschauer murmur "
     "gemurmel ovation bravo pfiffe buhrufe volk$ protest rally$ skandier congregation gemeinde"),
    ("Menschen", "Körper & Essen", "heartbeat r:heart\\s?beat herzschlag pulse$ stomach magen eating eat$ chew "
     "kauen essen$ drink$ drinking trinken swallow$ schlucken bite$ slurp schlürf lick$ gulp munch crunch$ "
     "schmatzen digestion belch snort snorts snorting"),
    ("Menschen", "Reden & Ansagen", "speech speeches rede$ reden announcer announcement ansage durchsage "
     "interview countdown message command lecture vortrag sermon predigt auctioneer auktion narrator sprecher commentator "
     "kommentator r:public\\s?address conversation gespräch unterhaltung dialog dialogue"),
    ("Menschen", "Kleidung & Stoff", "cloth$ clothing clothes fabric zipper zip$ velcro leather jacket coat$ "
     "rustle kleidung stoff$ reißverschluss reißverschluß schuhe shoes leder jacke mantel rascheln backpack rucksack hanger kleiderbügel "
     "klettverschluss denim jeans silk seide apron schürze glove handschuh umbrella regenschirm"),
    ("Menschen", "Stimmen & Laute", "voice voices vocal vocals scream screams shout yell laugh laughs laughter "
     "laughing giggle cry$ crying sob$ cough sneeze breath breathing gasp sigh snore burp hiccup kiss moan "
     "groan grunt yawn whisper sing$ stimme stimmen schrei schreie lachen lacht weinen husten niesen atmen "
     "atmung schnarchen rülps flüstern stöhnen gähnen spucken spit$ gargle gurgeln vomit kotzen male$ female "
     "man$ woman mann$ frau$ men$ women human$ humans mensch$ menschen hum$ humming summen whistling pfeifen "
     "räuspern seufzen kichern gelächter wimmern schluchzen jammern heulen$ exhale inhale panting hecheln "
     "sniff schnüffel choking würgen"),

    ("Türen & Mechanik", "Schlösser & Schlüssel", "lock$ locks unlock key$ keys latch bolt padlock schloss "
     "schlüssel riegel vorhängeschloss handcuffs handschellen keyring schlüsselbund deadbolt türschloss "
     "r:combination\\s?lock tresor safe$"),
    ("Türen & Mechanik", "Quietschen & Knarren", "squeak squeaks squeaky creak creaks creaking squeal quietsch "
     "knarr knarz rattle rattles klappern rappel scrape schaben scratch kratz hinge scharnier ächzen"),
    ("Türen & Mechanik", "Schalter & Klicks", "switch switches click clicks button lever knob schalter klick "
     "knopf hebel toggle ratchet ratsche crank kurbel servo snap$ lichtschalter r:light\\s?switch dial$ drehknopf "
     "taste$ tasten druckknopf"),
    ("Türen & Mechanik", "Fenster, Schubladen & Möbel", "window windows fenster drawer schublade cabinet cupboard "
     "schrank$ schränke closet blind$ blinds shutter$ shutters rolladen rollladen jalousie curtain vorhang "
     "chair stuhl stühle table$ tisch$ bed$ bett$ sofa furniture möbel lid$ deckel box$ boxes kiste kisten "
     "case$ koffer suitcase trunk$ truhe chest$ locker spind crate bench bank$ hocker stool regal shelf"),
    ("Türen & Mechanik", "Türen & Tore", "door doors r:[a-zäöüß]*tür(en)?\\b r:[a-zäöüß]*tor(e)?\\b gate$ gates "
     "hatch luke knock knocks knocking klopfen slam$ doorknob klinke r:screen\\s?door drawbridge zugbrücke "
     "portal doorway eingang turnstile drehkreuz"),
    ("Türen & Mechanik", "Öffnen & Schließen", "r:open(s|ing)?\\s?(&|and|/)\\s?clos r:open\\s?close "
     "r:öffnen\\s?(und|&)\\s?schließen"),

    ("Haushalt", "Bad & Sanitär", "bathroom badezimmer shower dusche toilet toilette flush spülung sink$ "
     "waschbecken faucet tap$ wasserhahn bathtub badewanne r:brush(ing)?\\s?teeth zähneputzen razor rasier shave "
     "shaving r:hair\\s?dryer föhn haartrockner washbowl toothbrush zahnbürste urinal klo$ wc$ drain abfluss plunger"),
    ("Haushalt", "Küche", "kitchen küche dish$ dishes plate$ plates cup$ cups cutlery silverware fork$ spoon "
     "pot$ pots pan$ pans kettle toaster microwave mikrowelle oven stove fridge refrigerator blender mixer$ "
     "coffee kaffee cooking kochen frying braten boil$ boiling geschirr teller tasse tassen besteck gabel "
     "löffel topf töpfe pfanne kessel herd$ backofen kühlschrank spülmaschine dishwasher bottle bottles flasche "
     "flaschen cork$ korken r:can\\s?opener dosenöffner eingießen r:ice\\s?cubes eiswürfel sizzle brutzel "
     "barbecue grill$ soda cocktail food popcorn thermos peppermill pfeffermühle entsafter jerky "
     "teekessel kaffeemaschine espresso mug$ bowl$ schüssel tupperware corkscrew korkenzieher sektkorken "
     "champagne sekt bierflasche wineglass weinglas glas$ gläser"),
    ("Haushalt", "Haushaltsgeräte", "vacuum staubsauger r:washing\\s?machine waschmaschine dryer$ trockner "
     "iron$ ironing bügel fan$ fans ventilator r:air\\s?condition klimaanlage heater heizung r:sewing\\s?machine "
     "nähmaschine appliance haushaltsgerät radiator heizkörper humidifier thermostat boiler$ durchlauferhitzer"),
    ("Haushalt", "Uhren & Glocken", "clock clocks uhr$ uhren watch$ tick$ ticks ticking ticken r:alarm\\s?clock "
     "wecker r:cuckoo\\s?clock kuckucksuhr chime chimes bell$ bells glocke glocken kirchenglocke doorbell "
     "türklingel klingel gong$ glockenspiel glockenschlag stundenschlag carillon cowbell kuhglocke schelle "
     "handbell windchime windspiel turmuhr standuhr armbanduhr stopwatch stoppuhr metronome metronom"),
    ("Haushalt", "Garten & Hof", "garden garten lawn$ rasen$ r:lawn\\s?mower rasenmäher hedge hecke heckenschere "
     "rake$ harke shovel schaufel dig$ digging graben$ gartenschlauch sprinkler rasensprenger wheelbarrow "
     "schubkarre spade spaten hoe$ hacke broom besen fegen sweeping$ bucket eimer gießkanne r:watering\\s?can "
     "pruning trimmer leaf$ leaves laub firehose hose$ nozzle schlauch scythe sense$"),
    ("Haushalt", "Papier & Kleinkram", "paper papier book$ books buch$ bücher page$ pages newspaper zeitung "
     "envelope umschlag briefumschlag cardboard karton pappe tear$ zerreißen crumple knüllen scissors schere "
     "tape$ klebeband pen$ pencil stift bleistift writing schreiben$ coin coins münze münzen money geld "
     "match$ matches streichholz lighter feuerzeug candle kerze sponge schwamm wipe$ wischen r:blister\\s?pack "
     "packaging verpackung r:plastic\\s?bag plastiktüte tüte bag$ bags tasche wallet geldbörse purse "
     "magazine zeitschrift letter$ brief$ briefkasten mailbox package paket wrapping geschenkpapier "
     "cigarette zigarette pfeife$ ashtray aschenbecher spray$ spraydose aerosol can$ cans dose$ dosen "
     "jar$ einmachglas toy$ toys spielzeug balloon luftballon scrub scrubbing brush$ bürste carpet teppich "
     "laundry wäsche shake$ shaking schütteln tarp drapes marbles murmeln nylon"),

    ("Technik & Büro", "Telefon", "telephone phone$ phones telefon handy r:cell\\s?phone r:mobile\\s?phone "
     "wählen wählscheibe ringtone klingelton r:busy\\s?signal besetztzeichen freizeichen r:dial\\s?tone "
     "r:answering\\s?machine anrufbeantworter payphone r:pay\\s?phone telefonzelle hörer receiver$ touchtone"),
    ("Technik & Büro", "Büro", "office büro typewriter schreibmaschine stapler tacker photocopier copier kopierer "
     "fax telefax printer drucker shredder aktenvernichter r:adding\\s?machine calculator taschenrechner "
     "r:cash\\s?register kasse$ registrierkasse r:pencil\\s?sharpener anspitzer locher r:hole\\s?punch "
     "aktenordner filing rolodex stempel stamp$ büroklammer paperclip whiteboard tafel$ kreide chalk typing selectric teletype telex fernschreiber"),
    ("Technik & Büro", "Foto & Film", "camera kamera r:camera\\s?shutter auslöser fotoapparat r:film\\s?projector "
     "filmprojektor projector projektor polaroid r:motor\\s?drive photo$ foto$ camcorder filmkamera "
     "r:slide\\s?projector diaprojektor flashbulb blitzgerät clapper filmklappe"),
    ("Technik & Büro", "Funk, Radio & TV", "radio funk$ funkgerät funkspruch walkie cb$ r:two\\s?way intercom "
     "gegensprech static$ tuning r:short\\s?wave kurzwelle tv$ television fernseh morse telegraph telegraf "
     "transmission antenna megaphone megafon loudspeaker lautsprecher r:white\\s?noise r:pink\\s?noise "
     "r:test\\s?tone testton squelch interference störung sender$ rundfunk broadcast transistor grammophon "
     "phonograph zeitsignal gramophone plattenspieler turntable schallplatte"),
    ("Technik & Büro", "Medizin & Labor", "hospital krankenhaus medical medizin doctor arzt dentist zahnarzt "
     "surgery operation$ ekg r:heart\\s?monitor respirator beatmung stethoscope stethoskop laboratory labor$ "
     "lab$ syringe spritze r:x-?ray röntgen gurney wheelchair rollstuhl defibrillator ventilator$ scalpel "
     "skalpell bedpan infusion pill$ pills tabletten klinik clinic praxis hemostat stretcher suction"),
    ("Technik & Büro", "Alarme & Signale", "alarm alarms buzzer buzzers summer$ signal$ signale warning warn "
     "warnton beeper pager r:fire\\s?alarm feueralarm r:smoke\\s?detector rauchmelder klaxon timer$ "
     "r:burglar\\s?alarm alarmanlage autoalarm r:car\\s?alarm hupen warnsignal signalton airhorn r:air\\s?horn "
     "horn$ horns tröte whistle$ whistles pfiff trillerpfeife pfeife"),
    ("Technik & Büro", "Computer & Elektronik", "computer keyboard$ tastatur r:mouse\\s?click r:hard\\s?drive "
     "r:disk\\s?drive floppy festplatte laufwerk pc$ laptop electronic electronics elektronisch elektronik beep "
     "beeps bleep piep piepton modem scanner r:dat-?recorder r:tape\\s?recorder tonband kassette cassette vcr "
     "videorecorder r:cd\\s?player r:video\\s?game videospiel telemetry gadget gerät$ geräte device joystick "
     "console konsole terminal$ diskette cdrom r:cd-?rom rechner$ datenverarbeitung mainframe bildschirm monitor$"),

    ("Industrie & Werkzeug", "Baustelle", "construction baustelle bulldozer excavator bagger kran$ crane$ cranes "
     "r:cement\\s?mixer betonmischer r:pile\\s?driver ramme demolition abriss scaffolding gerüst backhoe "
     "steamroller walze$ r:road\\s?work straßenbau jackhammer presslufthammer abbruch r:wrecking\\s?ball "
     "abrissbirne bauarbeiten asphalt paving"),
    ("Industrie & Werkzeug", "Werkzeuge", "tool$ tools werkzeug hammer hämmer saw$ saws sawing säge sägen "
     "drill$ drills drilling bohrer bohrmaschine bohren screwdriver schraubenzieher schrauber wrench "
     "schraubenschlüssel sander schleif grinder nail$ nails nagel nägel chisel meißel axe axt chop$ chopping "
     "hacken$ hobel feile pliers zange welding weld$ schweißen schweiß soldering löten lötkolben chainsaw "
     "kettensäge r:staple\\s?gun riveter niet anvil amboss blacksmith schmied schmiede sharpen workshop "
     "werkstatt kreissäge r:circular\\s?saw stichsäge bandsäge hacksaw handsäge mallet crowbar brecheisen "
     "vise schraubstock sandpaper schmirgel r:nail\\s?gun r:air\\s?tool winch winde pulley flaschenzug"),
    ("Industrie & Werkzeug", "Dampf & Druckluft", "steam dampf dampfmaschine r:air\\s?release r:air\\s?hiss "
     "hiss zisch pressure druckluft r:air\\s?burst valve ventil vent$ boiler dampfkessel pneumatic pneumatik "
     "compressor kompressor airbrush r:air\\s?compressor überdruck dampfpfeife air$ furnace"),
    ("Industrie & Werkzeug", "Elektrik", "electric electricity electrical elektrisch strom$ spark sparks funken "
     "arc$ arcing zap$ r:short\\s?circuit kurzschluss transformer trafo neon fluorescent leuchtstoff "
     "voltage hochspannung generator stromgenerator tesla brummen elektro r:power\\s?(up|down|on|off) "
     "circuit relay relais fuse sicherung"),
    ("Industrie & Werkzeug", "Maschinen & Motoren", "machine machines machinery maschine maschinen motor$ motors "
     "motoren engine$ engines pump$ pumps pumpe turbine conveyor förderband press$ presse hydraulic hydraulik "
     "factory fabrik mill$ mühle industrial industrie industry werk$ r:printing\\s?press druckmaschine "
     "druckerei loom webstuhl stahlwerk brauerei brewery r:assembly\\s?line fließband gear$ gears zahnrad "
     "getriebe centrifug zentrifuge lathe drehbank refinery raffinerie sawmill sägewerk foundry gießerei "
     "elevator aufzug fahrstuhl escalator rolltreppe lift$ dispenser automat$ r:vending\\s?machine "
     "getränkeautomat mechanical mechanisch mechanism mechanik apparatus anlage aggregat diesel dieselmotor "
     "rotor piston kolben stanze stamping packaging$ abfüll bottling thrasher thresher dreschmaschine "
     "watermill wassermühle windmill windmühle"),

    ("Waffen & Kampf", "Explosionen", "explosion explosions explode blast$ blasts bomb$ bombs bombe bomben "
     "grenade granate dynamite dynamit detonation mortar mörser cannon kanone artillery artillerie missile "
     "rakete raketen r:rocket\\s?launcher firework fireworks feuerwerk firecracker böller mine$ minen "
     "r:depth\\s?charge nuclear atombombe sprengung sprengen torpedo napalm bazooka panzerfaust"),
    ("Waffen & Kampf", "Schusswaffen", "gun$ guns gunshot gunshots pistol rifle shotgun r:machine\\s?gun "
     "revolver handgun uzi r:ak-?47 r:m-?16 magnum colt$ shot$ shots gunfire ricochet bullet bullets reload "
     "schuss schüsse pistole gewehr maschinengewehr querschläger kugel$ kugeln nachladen durchladen muzzle "
     "silencer schalldämpfer kaliber caliber r:9\\s?mm firearm musket muskete flintlock arrow arrows pfeil "
     "pfeile crossbow armbrust bow$ archery bogenschießen shooting schießen schießerei salve sniper carbine "
     "winchester luger beretta glock$ r:m-?60 mauser r:\\.(22|38|44|45|357)\\b shell$ shells patronen hülsen "
     "weapon weapons waffe waffen gatling flak$"),
    ("Waffen & Kampf", "Klingen & Rüstung", "sword swords schwert schwerter knife knives messer blade blades "
     "klinge dagger dolch stab$ stabs stich$ slash sheath scheide$ armor armour rüstung shield$ schild$ "
     "r:chain\\s?mail kettenhemd lance lanze spear speer whip$ whips peitsche guillotine beheading enthaupt "
     "säbel sabre saber machete degen rapier axthieb morgenstern mace$"),
    ("Waffen & Kampf", "Schläge & Kampf", "punch punches kick$ kicks slap$ slaps fight fights fighting "
     "r:body\\s?fall bodyfall r:martial\\s?arts karate r:kung\\s?fu wrestling ringen$ boxing boxen boxkampf "
     "kampf$ kämpfe faustschlag tritt$ ohrfeige prügel choke$ r:neck\\s?break r:bone\\s?break genickbruch "
     "judo brawl schlägerei beating strangle"),
    ("Waffen & Kampf", "Militär", "military militär army armee tank$ tanks panzer battle battles schlacht war$ "
     "krieg soldier soldiers soldat soldaten troops truppen warship kriegsschiff apocalypse combat gefecht "
     "infantry kavallerie cavalry platoon bunker kaserne drill$ navy luftwaffe r:air\\s?raid luftangriff "
     "fliegeralarm warfare"),

    ("Aufprall & Bruch", "Glas & Scherben", "r:glass?\\b.{0,25}(break|broke|smash|shatter|crash|crack) "
     "r:(break|smash|shatter|crack)\\w*\\b.{0,25}glass? glasbruch scherben zerbrech zersplitter shatter "
     "shatters zerspringt r:bottle\\s?break r:window\\s?break porzellan china$ ceramic keramik crockery "
     "r:[a-zäöüß]*glas\\b.{0,20}(bruch|zerbr|klirr|splitter) klirren"),
    ("Aufprall & Bruch", "Crash & Zerstörung", "crash crashes collision wreck smash smashes smashing destroy "
     "destruction debris rubble collapse zusammenstoß unfall zerstör trümmer einsturz kollision autounfall "
     "r:car\\s?crash pileup demolish zusammenbruch"),
    ("Aufprall & Bruch", "Holz, Metall & Material", "wood$ wooden holz$ hölzern metal$ metallic metall$ "
     "plastic plastik rubber gummi concrete beton tin$ blech pipe$ pipes rohr$ rohre chain$ chains kette "
     "ketten cable kabel wire$ draht spring$ springs feder$ rope seil$ crack$ cracks break$ breaks breaking "
     "snap$ split$ brechen bricht knacken splittern crunch$ crunching knirschen plank brett bretter barrel "
     "fass$ fässer bamboo bambus pottery sheetmetal steel$ stahl ladder leiter board$ log$ logs ast$ äste zweig twig branch styrofoam styropor ball$ bälle "
     "bounce hüpfen roll$ rolling rollen drag$ dragging schleifen$ ziehen"),
    ("Aufprall & Bruch", "Aufprall & Schläge", "impact impacts thud thump bang$ bangs hit$ hits pound$ pounding "
     "drop$ drops dropped dropping pops$ pop$ throw$ fall$ falls falling aufprall aufschlag schlag$ schläge knall rumms dumpf fallen$ "
     "fällt bump$ clunk clank clang plop klatsch$ wumm poltern gepolter stoß$ stöße"),

    ("Sport & Freizeit", "Spiele & Jahrmarkt", "game$ games spiel$ spiele casino r:slot\\s?machine spielautomat "
     "pinball flipper arcade cards$ karten$ kartenspiel dice würfel poker roulette chess schach carnival fair$ "
     "jahrmarkt kirmes oktoberfest amusement vergnügungspark rollercoaster achterbahn ferris riesenrad "
     "karussell carousel circus zirkus geisterbahn rummel lottery bingo billiards billard r:pool\\s?table "
     "darts dart$ kegeln kegelbahn bowling tischfußball kicker$ jukebox spielkarten paddleball r:roller\\s?coaster raffle boomerang bumerang picnic"),
    ("Sport & Freizeit", "Feste & Feiern", "party wedding hochzeit christmas weihnacht parade festival fest$ "
     "r:new\\s?year silvester birthday geburtstag ceremony zeremonie gottesdienst r:church\\s?service prayer "
     "gebet mosque moschee muezzin karneval fasching celebration feier$ volksfest prozession procession "
     "funeral beerdigung trauerzug"),
    ("Sport & Freizeit", "Sport", "sport$ sports football soccer fußball baseball softball basketball tennis "
     "golf$ hockey ski$ skiing skifahren skating schlittschuh eislaufen snowboard swimming schwimmen diving "
     "tauchen r:ping\\s?pong tischtennis badminton volleyball rugby fencing fechten gym$ fitness exercise "
     "weights hanteln stadium stadion referee schiedsrichter bandy curling squash fishing angeln rowing rudern "
     "athletics leichtathletik marathon trampoline trampolin surfing windsurf sailing segeln climbing klettern "
     "bicycling radrennen lacrosse polo$ handball turnen gymnastics skateboarding inline$ schwimmbad freibad "
     "hallenbad r:swimming\\s?pool pool$ trainer$ umkleide r:locker\\s?room racquet racket schläger puck "
     "eishockey sprungbrett chairlift skilift r:ski\\s?lift seilbahn"),

    ("Science-Fiction", "Laser & Energie", "laser lasers lazer phaser blaster r:ray\\s?gun energy energie "
     "plasma r:force\\s?field kraftfeld beam$ beams strahl$ strahlen photon teleport transporter$ "
     "disintegrat r:power\\s?surge stun$ tractor$"),
    ("Science-Fiction", "Raumschiffe & Antriebe", "spaceship r:space\\s?ship starship raumschiff spacecraft "
     "shuttle warp hyperspace thruster ion$ ufo r:flying\\s?saucer r:space\\s?station raumstation airlock "
     "luftschleuse r:escape\\s?pod raumfähre triebwerk antrieb$ hyperdrive starfighter mothership rocket$ "
     "rockets rakete$ raketenstart"),
    ("Science-Fiction", "Roboter & Interface", "robot robots roboter android cyborg droid hologram "
     "r:sci-?fi\\s?computer readout interface r:data\\s?stream r:hi-?tech hightech futuristic futuristisch "
     "scan$ scanner$ r:scan\\s?sweep sensor targeting bionic mechanoid"),
    ("Science-Fiction", "Weltraum & Fremde Welten", "space$ weltraum weltall alien aliens planet cosmic "
     "kosmisch galaxy galaxie void$ otherworld r:other\\s?world r:sci-?fi r:science\\s?fiction interstellar "
     "außerirdisch extraterrestrial matrix$ dimension realm sci$"),

    ("Horror & Fantasy", "Blut & Knochen", "blood blut gore$ gory bone$ bones knochen flesh fleisch guts squish "
     "splat slime schleim decapit torture folter eingeweide entrails stabbing dismember"),
    ("Horror & Fantasy", "Monster & Kreaturen", "monster monsters creature creatures kreatur beast bestie demon "
     "dämon dragon drache dinosaur dino$ raptor r:t-?rex jurassic werewolf werwolf vampire vampir ghost geist$ "
     "geister gespenst zombie zombies ghoul ogre troll goblin witch hexe growl growls snarl roar$ roars "
     "brüllen knurren fauchen ungeheuer mutant godzilla kraken tyrannosaurus"),
    ("Horror & Fantasy", "Magie & Mythen", "magic magie magical zauber spell$ wizard fairy fee$ myth myths "
     "mythen legend legends legende enchant mystic mystisch sorcerer elf$ elves dwarf zwerg"),
    ("Horror & Fantasy", "Unheimlich", "eerie eery spooky scary creepy horror haunted evil sinister unheimlich "
     "grusel gespenstisch nightmare albtraum hell$ hölle graveyard friedhof crypt gruft dungeon kerker "
     "suspense tension$ ominous doom$ dread terror$ düster bedrohlich schaurig macabre"),

    ("Cartoon & Comedy", "Cartoon & Comedy", "cartoon cartoons comedy comic comical funny boing bonk "
     "r:slide\\s?whistle kazoo honk$ r:squeak\\s?toy sproing zonk twang wacky silly toon toons "
     "r:hanna-?barbera disney lustig komisch slapstick raspberry fart furz zany goofy bloop blip$ boink "
     "quietscheente r:rubber\\s?duck clown lachsack r:whoopee tröt"),

    ("Design-Elemente", "Whooshes & Sweeps", "whoosh whooshes swoosh swish swishes sweep$ sweeps sweeper swell$ "
     "riser r:fly\\s?by flyby doppler wisch$ r:pass\\s?by$ zoom$ zooms vorbeiflug vorbeirauschen"),
    ("Design-Elemente", "Hits & Stingers", "stinger sting$ accent akzent logo$ logos ident$ stager burst$ boom$ "
     "booms braam chord$ chords akkord r:orchestra(l)?\\s?hit intense dramatic dramatisch climax tusch "
     "r:hit\\s?x\\d fanfare$"),
    ("Design-Elemente", "Drones & Flächen", "drone drones pad$ pads texture textur soundscape rumble rumbles "
     "grollen dröhnen r:low\\s?end sub$ ambient$ klangfläche klangteppich bed$ beds"),
    ("Design-Elemente", "Synthetisch & Glitch", "synth synths synthetic synthesizer synthetisch glitch "
     "distortion verzerr noise$ noises modulation filter$ processed bearbeitet feedback pattern sequence "
     "sequenz riff riffs arpeggio tone$ tones sine sinus oscillator oszillator pulse$ pulses digital "
     "digitales r:production\\s?element transition übergang promo$ trailer$"),

    ("Musik & Instrumente", "Percussion", "drum$ drums trommel trommeln schlagzeug snare r:kick\\s?drum "
     "r:bass\\s?drum tom$ toms cymbal cymbals becken$ tambourine tamburin timpani pauke pauken percussion "
     "perkussion bongo bongos conga congas triangle triangel woodblock rimshot r:drum\\s?roll trommelwirbel "
     "castanets kastagnetten maracas shaker tabla taiko vibraslap claves guiro schlaginstrument bong$ bongs"),
    ("Musik & Instrumente", "Gesang & Chor", "choir chor$ chöre singing gesang opera oper$ yodel jodel "
     "gregorian gregorianisch r:native\\s?american\\s?singing sänger sängerin singer choral"),
    ("Musik & Instrumente", "Instrumente", "piano klavier flügel$ guitar gitarre violin geige cello "
     "trumpet trompete trombone posaune saxophone saxophon flute flöte clarinet klarinette organ orgel harp$ "
     "harfe accordion akkordeon harmonica mundharmonika banjo bagpipe dudelsack tuba bugle orchestra orchester "
     "band$ instrument instruments instrumente r:music\\s?box spieluhr xylophone vibraphone mandolin zither "
     "sitar didgeridoo alphorn kontrabass oboe fagott horn$ fiddle ukulele harpsichord cembalo keyboard "
     "streicher strings bläser brass$ tuning$ stimmen$ saxaphone sax$"),
    ("Musik & Instrumente", "Jingles & Musik", "jingle jingles r:music\\s?bed theme$ thema tune$ tunes melody "
     "melodie song$ songs lied$ lieder intro$ outro bumper rock$ dance$ jazz music musik anthem hymne waltz "
     "walzer march$ marsch$ r:game\\s?show r:talk\\s?show sitcom polka blues$ reggae techno disco ballad "
     "samba tango swing$ country$ folk$ volksmusik blasmusik kapelle fanfare"),
]

# Ambiente: nur wenn Name oder Ordner sagen, dass es eine Atmo ist.
ATMO_MERKMAL = ("r:ambien[ct]e ambiance atmo atmos atmosphere atmosphäre r:atmosph background backgrounds walla "
                "r:room\\s?tone raumton hintergrund stimmung stimmungen umgebung umgebungen skyline "
                "r:general\\s?(ambience|activity) "
                "traffic verkehr$ straßenverkehr stadtverkehr city$ stadt$ streetatmo")
ATMO_ORDNER = "innenaufnahmen aussenaufnahmen außenaufnahmen"  # nur als Ordnername ein Atmo-Zeichen
ALLGEMEIN = [  # greifen nur, wenn sonst kein Stichwort im Namen trifft
    ("Tiere", "Wildtiere", "animal animals tier$ tiere"),
    ("Fahrzeuge", "Autos", "vehicle vehicles fahrzeug fahrzeuge"),
    ("Menschen", "Stimmen & Laute", "people person leute"),
    ("Design-Elemente", "Synthetisch & Glitch", "effect effects effekt effekte fx$ sfx$ geräusch sound$ sounds klang$ klänge"),
]
ATMO = [
    ("Urban", "Raumton & Stille", "r:room\\s?tone raumton r:quiet\\s?room stille silence leerer$ empty$"),
    ("Urban", "Bahnhof, Flughafen & Hafen", "airport flughafen terminal$ station$ bahnhof bahnsteig harbour harbor hafen "
     "port$ r:train\\s?interior mitfahrt r:bus\\s?station r:service\\s?station raststätte parkhaus "
     "r:parking\\s?(lot|garage) parkplatz tunnel pier dock$ docks marina abflughalle wartesaal "
     "r:subway\\s?station u-bahnhof"),
    ("Urban", "Arbeit & Industrie", "industry industrie industrial factory fabrik construction baustelle "
     "workshop werkstatt warehouse lager$ lagerhalle office büro newsroom r:stock\\s?exchange börse plant$ "
     "werk$ mine$ bergwerk shipyard werft"),
    ("Urban", "Innenräume & Menschen", "interior interiors innen innenraum room$ rooms raum$ räume restaurant "
     "bar$ bars pub$ kneipe cafe café store stores shop$ geschäft laden$ mall kaufhaus supermarket supermarkt "
     "hospital krankenhaus school schule church kirche museum library bibliothek lobby foyer hotel theater "
     "theatre kino cinema crowd crowds menge publikum walla party people leute menschen stimmen voices "
     "casino ballroom house apartment salon shopping kühlraum gewölbe betriebsraum bank$ courtroom gericht classroom klassenzimmer cafeteria kantine mensa gym$ arena "
     "stadium stadion saal halle hall$ market markt marktplatz bazaar basar"),
    ("Natur", "Wasser & Küste", "ocean sea$ beach strand coast küste surf$ waves wellen brandung lake see$ river "
     "fluss waterfall wasserfall meer$ shore ufer bay$ bucht lagoon lagune swamp sumpf marsh"),
    ("Natur", "Landschaft", "nature natur forest wald jungle dschungel rainforest regenwald countryside "
     "country$ rural ländlich ländliche land$ meadow wiese field feld mountain berg berge desert wüste farm "
     "bauernhof barn$ night$ nacht morning morgen dawn dusk evening abend birds vögel crickets grillen frogs "
     "park$ garden garten woods savanna savanne prairie canyon cave höhle wind$ rain$ regen swamp$ landschaft"),
    ("Urban", "Straße & Verkehr", "city cities stadt städte urban suburban suburb vorstadt street strasse straße "
     "traffic verkehr highway freeway autobahn intersection kreuzung downtown innenstadt town$ village dorf "
     "residential wohngebiet neighborhood rooftop square$ platz$ plaza boulevard alley gasse fußgängerzone "
     "*straße *kreuzung "
     "r:pedestrian marktplatz skyline bridge brücke"),
]
ATMO_SONST = ("Urban", "Länder & Orte")

# Sammlungen, deren Ordner allein schon alles sagt. Geprüft wird der ganze Quellpfad.
def lade_sammlungen(pfad=None):
    """Regeln für die eigenen Sammlungen: welcher Quellordner wohin gehört, wenn der Name schweigt.

    Sie stehen in sammlungen.lokal.json neben diesem Programm (Vorlage: sammlungen.beispiel.json)
    und bleiben auf dem Rechner, weil sie verraten, welche Bibliotheken man besitzt.
    Gibt (sammlungen, atmo) zurück: [(muster, (haupt, unter))] und ein Muster für Atmo-Sammlungen.
    """
    pfad = Path(pfad or os.environ.get("OWL_SAMMLUNGEN") or Path(__file__).with_name("sammlungen.lokal.json"))
    try:
        daten = json.loads(pfad.read_text(encoding="utf-8"))
    except OSError:
        return [], ""
    return [(m, (haupt, unter)) for m, haupt, unter in daten.get("sammlungen", [])], daten.get("atmo", "")


SAMMLUNGEN, ATMO_SAMMLUNGEN = lade_sammlungen()

ABKUERZUNGEN = {"ext", "int", "cu", "pov", "ls", "ms", "ws", "fx", "sfx", "tv", "pa", "cb", "vw", "bmw", "lkw",
                "pkw", "us", "usa", "uk", "nyc", "dc", "ii", "iii", "iv", "vi", "ufo", "pc", "cd", "dat", "ekg",
                "atv", "mg", "ak", "wc", "id", "dj", "ac", "bg", "hi", "lo", "imm", "ls", "rs", "lfe"}


_WORT = re.compile(r"[a-zäöüß0-9]+")
ENDUNGEN = ("", "s", "es", "e", "en", "n", "er", "ing", "ed")


@functools.lru_cache(maxsize=8192)
def _zerlege(text):
    """Zerlegt einen Text einmal in Wörter und alle ihre Anfänge, jeweils mit Fundstelle."""
    woerter, anfaenge = {}, {}
    for m in _WORT.finditer(text):
        w = m.group(0)
        woerter.setdefault(w, m.span())
        for i in range(1, len(w) + 1):
            anfaenge.setdefault(w[:i], m.span())
    return woerter, anfaenge


class Muster:
    """Eine Stichwortliste. Einfache Wörter werden über Wortlisten gesucht statt über
    einen langen regulären Ausdruck, sonst dauern 50.000 Namen eine halbe Stunde.

    Mit ganz=True treffen einfache Wörter nur als ganzes Wort, und "wort~" trifft am Wortanfang.
    """

    def __init__(self, woerter, ganz=False):
        self.genau, self.anfang, teile = set(), set(), []
        for w in woerter.split():
            if w.startswith("r:"):
                teile.append(w[2:])
            elif w.startswith("*"):
                teile.append(re.escape(w[1:]))
            elif w.endswith("~"):
                self.anfang.add(w[:-1])
            elif w.endswith("$"):
                self.genau.add(w[:-1])
            elif ganz:
                self.genau.add(w)
            elif len(w) >= 5:
                self.anfang.add(w)
            else:  # kurze Wörter: nur mit Beugungsendung ("car" trifft "cars", "boar" nicht "board")
                self.genau.update(w + endung for endung in ENDUNGEN)
        for menge in (self.genau, self.anfang):  # Wörter mit Bindestrich o. ä. kann die Wortliste nicht finden
            for w in [w for w in menge if not _WORT.fullmatch(w)]:
                menge.discard(w)
                teile.append(r"(?<![a-zäöüß])" + re.escape(w) + (r"(?![a-zäöüß])" if menge is self.genau else ""))
        self.regex = re.compile("|".join(f"(?:{t})" for t in teile)) if teile else None

    def spannen(self, text):
        """Alle Fundstellen im Text als Menge von (anfang, ende)."""
        if not text:
            return set()
        woerter, anfaenge = _zerlege(text)
        gefunden = {woerter[w] for w in self.genau & woerter.keys()}
        gefunden |= {anfaenge[w] for w in self.anfang & anfaenge.keys()}
        if self.regex:
            gefunden |= {m.span() for m in self.regex.finditer(text)}
        return gefunden

    def search(self, text):
        """Die vorderste Fundstelle als (anfang, ende) oder None."""
        gefunden = self.spannen(text)
        return min(gefunden) if gefunden else None


def _muster(woerter, ganz=False):
    return Muster(woerter, ganz)


_KAT = [(haupt, unter, _muster(w)) for haupt, unter, w in KATEGORIEN]
_ATMO = [(haupt, unter, _muster(w)) for haupt, unter, w in ATMO]
_ATMO_MERKMAL = _muster(ATMO_MERKMAL)
_ATMO_ORDNER = _muster(ATMO_ORDNER)
_ALLGEMEIN = [(haupt, unter, _muster(w)) for haupt, unter, w in ALLGEMEIN]


def setze_sammlungen(sammlungen, atmo=""):
    """Stellt die Sammlungsregeln ein (beim Start aus der lokalen Datei, in Tests von Hand)."""
    global _SAMMLUNG, _ATMO_SAMMLUNG
    _SAMMLUNG = [(re.compile(m, re.I), tuple(ziel)) for m, ziel in sammlungen]
    _ATMO_SAMMLUNG = re.compile(atmo or r"(?!)", re.I)


setze_sammlungen(SAMMLUNGEN, ATMO_SAMMLUNGEN)

_CODE = re.compile(r"\s*#[0-9A-Fa-f]{4,6}$")                   # "Name der Aufnahme#1A2B3"
_TRACK = re.compile(r"^(?:\d{1,3}[-.]\d{1,3}|\d{1,3})\s*[-.]?\s+(?=\S)")  # "07 ", "7-16 ", "21-61 "
_NUR_NUMMER = re.compile(r"^(?:(?:artist|various)\s*-\s*)?(?:\d+\s*-\s*)?(?:track|titel|audiotrack)\s*\d+$|^FG\d+$|^\d+$", re.I)
_DOS = re.compile(r"^[A-Z0-9_!&'-]{1,8}~\d+(?:\s\d+)?$")       # "RANGIE~1"


def nfc(text):
    return unicodedata.normalize("NFC", text or "")


def _klein(text):
    """Text für die Stichwortsuche: klein, ohne Unterstriche, mit einfachen Leerzeichen."""
    return re.sub(r"\s+", " ", re.sub(r"[_/\\]+", " ", nfc(text).lower())).strip()


def _grossklein(name):
    """Schreibt Namen in GROSSBUCHSTABEN lesbar um, lässt Kürzel und Typnummern stehen."""
    letters = [c for c in name if c.isalpha()]
    if not letters or sum(c.isupper() for c in letters) / len(letters) < 0.85:
        return name

    def wort(m):
        w = m.group(0)
        if any(c.isdigit() for c in w) or w.lower() in ABKUERZUNGEN:
            return w
        return w[0] + w[1:].lower()
    return re.sub(r"[^\W_]+(?:'[^\W_]+)?", wort, name)


def saubere_name(dateiname, titel="", nummeriert=True, album=""):
    """Macht aus Dateiname und eingebettetem Titel einen lesbaren Namen.

    `nummeriert` sagt, ob in diesem Quellordner führende Zahlen Tracknummern
    sind. Bei "18 Wheeler" sind sie es nicht.
    Gibt (name, art) zurück. art: "ok", "gekuerzt" (Ende fehlt), "ohne_namen".
    """
    stamm = nfc(dateiname).strip()
    stamm = re.sub(r"\.(aif|aiff|aifc|wav|mp3|m4a|flac)$", "", stamm, flags=re.I)
    titel = nfc(titel).strip()
    art = "ok"
    if _CODE.search(stamm):
        stamm = _CODE.sub("", stamm)
        art = "gekuerzt"

    def ohne_track(t):
        return _TRACK.sub("", t, count=1) if nummeriert else t

    kern = ohne_track(stamm)
    # Der Titel gewinnt, wenn er mit demselben Text beginnt und länger ist (der Dateiname wurde gekappt).
    if titel:
        tkern = ohne_track(titel)
        if len(tkern) > len(kern) and _klein(tkern).startswith(_klein(kern)[:20]):
            kern, art = tkern, "ok"
    kern = re.sub(r"_\s|\s{2,}", ", ", kern)
    kern = re.sub(r"[_\\/]+", " ", kern)
    kern = re.sub(r"\s+", " ", kern).strip(" -–,.;:")
    if _NUR_NUMMER.match(kern) or _DOS.match(kern) or len(kern) < 2:
        quelle = re.sub(r"\s+", " ", nfc(album)).strip()
        lesbar = re.sub(r"~", " ", kern).title() if _DOS.match(kern) else kern
        lesbar = re.sub(r"^(?:artist|various)\s*-\s*", "", lesbar, flags=re.I)
        return (f"{quelle} – {lesbar}" if quelle else lesbar)[:140], "ohne_namen"
    return _grossklein(kern)[:140], art


def _thema(name):
    """Der Anfang des Namens bis zum ersten Trenner nennt meist die Sache selbst."""
    m = re.split(r",|;|:|\s-\s|\s–\s|\(| {2,}|_\s", nfc(name).strip(), maxsplit=1)
    return _klein(m[0]), (_klein(m[1]) if len(m) > 1 else "")


def _treffer(muster, text):
    return len(muster.spannen(text))


def kategorie(name, quellpfad=""):
    """Bestimmt den Zielordner. Gibt (haupt, unter, stuetze) zurück."""
    return _kategorie(name, quellpfad)[:3]


def _kategorie(name, quellpfad=""):
    """Wie kategorie(), dazu als viertes die Sach-Kategorie des Namens, auch wenn
    die Datei als Atmo woanders landet ("Car ... Street Atmo" liegt in Urban, ist aber ein Auto).

    `name` ist der gesäuberte Name, `quellpfad` der Ordnerpfad der Datei im
    Quellarchiv (ohne Dateiname).
    """
    text = _klein(name)
    pfad_roh = nfc(quellpfad)
    pfad = _klein(re.sub(r"\b\d{3,5}\b", " ", pfad_roh))
    thema, rest = _thema(name)

    ordner_haupt = {}
    punkte = []
    for i, (haupt, unter, muster) in enumerate(_KAT):
        im_ordner = _treffer(muster, pfad)
        if im_ordner:
            ordner_haupt[haupt] = ordner_haupt.get(haupt, 0) + im_ordner
        stellen = muster.spannen(thema)
        im_thema = len(stellen)
        im_namen = 6 * min(im_thema, 2) + 2 * min(_treffer(muster, rest), 2)
        vorn = -min(stellen)[0] if stellen else -999  # bei Gleichstand gewinnt, was im Thema weiter vorn steht
        punkte.append([im_namen, im_ordner, i, haupt, unter, im_thema, vorn])
    for p in punkte:  # der Quellordner entscheidet zwischen Namen, die zweierlei heißen können ("crane")
        if p[0] and ordner_haupt.get(p[3]):
            p[0] += 3

    if not any(p[0] for p in punkte):  # nur allgemeine Wörter wie "animal": besser als gar nichts
        for haupt, unter, muster in _ALLGEMEIN:
            if muster.search(text):
                punkte.append([1, 0, 999, haupt, unter, 1 if muster.search(thema) else 0, 0])
                break

    letzter = _klein(pfad_roh.rsplit("/", 1)[-1])
    ist_atmo = bool(_ATMO_MERKMAL.search(text) or _ATMO_SAMMLUNG.search(pfad_roh)
                    or _ATMO_MERKMAL.search(letzter) or _ATMO_ORDNER.search(letzter))
    if ist_atmo:
        beste = max(((3 * _treffer(m, text) + _treffer(m, pfad), -i, h, u) for i, (h, u, m) in enumerate(_ATMO)),
                    default=(0,))
        nach_name = max(punkte, key=lambda p: (p[0], p[6], -p[2]))
        # Als Merkmal einer Atmo zählt nur, was vorn im Namen steht ("Car ... Streetatmo"),
        # nicht was nebenbei vorkommt ("Traffic ... with horns").
        vorn = max(punkte, key=lambda p: (p[5], p[0], p[6], -p[2]))
        sache = (vorn[3], vorn[4]) if vorn[5] > 0 else None
        atmo_im_namen = any(_treffer(m, text) for _, _, m in _ATMO) or bool(_ATMO_MERKMAL.search(text))
        if beste[0] > 0 and (atmo_im_namen or not sache):
            return beste[2], beste[3], "name" if atmo_im_namen else "ordner", sache
        if sache:
            return nach_name[3], nach_name[4], "name", sache
        return ATMO_SONST[0], ATMO_SONST[1], "ordner", None

    nach_name = max(punkte, key=lambda p: (p[0], p[6], -p[2]))
    if nach_name[0] > 0 and nach_name[2] != 999:
        return nach_name[3], nach_name[4], "name", (nach_name[3], nach_name[4])
    # Kein Ding im Namen, aber ein Ort ("Forest", "Airport", "Restaurant"): das ist eine Atmo
    ort = max(((_treffer(m, text), -i, h, u) for i, (h, u, m) in enumerate(_ATMO)), default=(0,))
    if ort[0] > 0:
        return ort[2], ort[3], "name", None
    if nach_name[0] > 0:
        return nach_name[3], nach_name[4], "name", (nach_name[3], nach_name[4])
    for muster, (haupt, unter) in _SAMMLUNG:
        m = muster.search(pfad_roh)
        if m:
            return haupt, unter.replace("{1}", m.group(1) if m.groups() else "").strip(), "sammlung", None
    nach_ordner = max(punkte, key=lambda p: (p[1], -p[2]))
    if nach_ordner[1] > 0:
        return nach_ordner[3], nach_ordner[4], "ordner", (nach_ordner[3], nach_ordner[4])
    return EXPERIMENTELL[0], EXPERIMENTELL[1], "keine", None


def herkunft(quellpfad, genre=""):
    """Hersteller und CD als Tags, damit die Herkunft nach dem Umsortieren erhalten bleibt."""
    teile = [t for t in nfc(quellpfad).split("/") if t]
    tags = []
    hersteller = re.sub(r"^SFX\s+", "", nfc(genre)).strip() or (teile[0] if teile else "")
    if hersteller:
        tags.append(hersteller)
    if len(teile) > 1 and teile[-1] not in tags:
        tags.append(teile[-1][:80])
    return tags


