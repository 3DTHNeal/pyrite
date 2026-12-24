"""The words the realistic search in realistic.py is made of: its employers, places, titles, posting text and mail.

The rule for anything added here: **nothing real, and nothing anyone could trace back.** The people, the employers, the
sentences, the pay, the days and the links are all invented. Learn a shape from a real search if you must (a pay range
that starts with a narrow space, a place that lists forty cities), then write your own words in that shape. Never
paraphrase a real posting or a real message, and never copy its figures. The only real things are public names a reader
in Pyrite has to know: cities, states and countries, from a spread that says nothing about where anyone lives or looks,
and the common names of tools and laws.
"""

# company, board, watched as, mail domain, what it makes. The first two dozen are the cast the tests and the demo use.
# Two hold another's name (Quill and Quill Robotics, Northwind and Northwind Fabrication), and seven are plain words. Each
# board's name ends in "example", so no link leads to somebody's real board.
EMPLOYERS = [
    ("Acme Robotics", "greenhouse", "acmerobotics-example", "acme-robotics.example", "warehouse robots"),
    ("Brightwater Motion", "workday", "brightwater-example", "brightwatermotion.example", "conveyor drives"),
    ("Globex Automation", "greenhouse", "globexautomation-example", "globex-automation.example", "bottling lines"),
    ("Initech Controls", "lever", "initechcontrols-example", "initech-controls.example", "boiler controls"),
    ("Stark Dynamics", "ashby", "stark-dynamics-example", "starkdynamics.example", "developer tools"),
    ("Wayne Aerospace", "workday", "wayneaero-example", "wayneaerospace.example", "drone autopilots"),
    ("Contoso Machines", "workday", "contoso-example", "contosomachines.example", "machine simulators"),
    ("Tyrell Systems", "greenhouse", "tyrellsystems-example", "tyrellsystems.example", "inspection cameras"),
    ("Umbrella Instruments", "workday", "umbrella-example", "umbrellainstruments.example", "infusion pumps"),
    ("Vandelay Motion", "greenhouse", "vandelaymotion-example", "vandelaymotion.example", "linear stages"),
    ("Hooli Autonomy", "ashby", "hooli autonomy example", "hooli-mail.example", "yard trucks"),
    ("Tessellate Robotics", "greenhouse", "tessellate-example", "tessellaterobotics.example", "tiling robots"),
    ("Quill Robotics", "ashby", "quillrobotics-example", "quillrobotics.example", "sorting arms"),
    ("Quill", "lever", "quill-example", "quill.example", "label printers"),
    ("Marlow Packaging", "workday", "marlow-example", "marlowpackaging.example", "carton folders"),
    ("Kestrel Controls", "greenhouse", "kestrelcontrols-example", "kestrelcontrols.example", "grain dryers"),
    ("Northwind Fabrication", "workday", "northwindfab-example", "northwindfabrication.example", "press brakes"),
    ("Northwind", "lever", "northwind-eu-example", "northwind.example", "wind vanes"),
    ("Ladle", "ashby", "ladle-example", "ladle.example", "kitchen robots"),
    ("Plumb", "greenhouse", "plumb-example", "plumb.example", "survey tools"),
    ("Since", "ashby", "since-example", "since.example", "log viewers"),
    ("Thimble", "greenhouse", "thimble-example", "thimble.example", "sewing robots"),
    ("Offcut", "lever", "offcut-example", "offcut.example", "saw controllers"),
    ("HALYARD", "workday", "halyard-example", "halyard.example", "winch drives"),
    ("Pike & Daughters Machine Co., Inc.", "greenhouse", "pikedaughters-example", "pikeanddaughters.example", "lathes"),
    ("O’Dowd’s Conveyors", "lever", "odowds-example", "odowdsconveyors.example", "belt scales"),
    ("Löwenzahn Antriebe GmbH", "greenhouse", "loewenzahn-example", "loewenzahn-antriebe.example", "gear motors"),
    ("Tern Avionics", "workday", "ternavionics-example", "ternavionics.example", "glider instruments"),
]
KEEN_ON = "Quill Robotics"

# Cities for postings, picked for their spelling (a period, a hyphen, a county, two states with one name) and their spread.
CITIES = [
    ("Tulsa", "OK", "Oklahoma"), ("Duluth", "MN", "Minnesota"), ("Chattanooga", "TN", "Tennessee"), ("Lubbock", "TX", "Texas"),
    ("Burlington", "VT", "Vermont"), ("Tucson", "AZ", "Arizona"), ("Erie", "PA", "Pennsylvania"), ("Omaha", "NE", "Nebraska"),
    ("Baton Rouge", "LA", "Louisiana"), ("Wilkes-Barre", "PA", "Pennsylvania"), ("St. Louis", "MO", "Missouri"),
    ("Springfield", "IL", "Illinois"), ("Springfield", "MO", "Missouri"), ("Rockford", "IL", "Illinois"), ("Mobile", "AL", "Alabama"),
    ("O'Fallon", "MO", "Missouri"), ("Bangor", "ME", "Maine"), ("Fargo", "ND", "North Dakota"), ("Wichita", "KS", "Kansas"),
    ("Albuquerque", "NM", "New Mexico"), ("Little Rock", "AR", "Arkansas"), ("Truth or Consequences", "NM", "New Mexico"),
]
NEAR_HOME = ["Madison, WI", "Middleton, WI", "Sun Prairie, WI", "Verona, WI", "Fitchburg, WI", "Waunakee, WI", "Janesville, WI"]
ABROAD = ["Stuttgart, Germany", "Hamburg", "Haifa", "Lyon", "Eindhoven", "Dublin", "Paris", "Toronto, ON, Canada", "Gdansk, Poland",
          "Guadalajara, Jalisco, Mexico", "Bengaluru, Karnataka, India", "Osaka, Japan"]

LEVELS = ["Senior", "Staff", "Principal", "Lead", "Senior/Staff", "Sr.", "Senior II", "Staff (L6)", "Sr. Principal"]
ROLES = ["Firmware Engineer", "Embedded Software Engineer", "Controls Engineer", "Motion Control Engineer", "Robotics Software Engineer",
         "Simulation Engineer", "AI Engineer", "Machine Learning Engineer", "Mechatronics Engineer", "Hardware-in-the-Loop Engineer"]
MANAGERS = ["Director, Embedded Software", "Manager, Firmware Engineering", "Head of Controls Engineering", "Technical Program Manager",
            "Senior Manager – Software Engineering", "Product Manager, Robotics", "Engineering Manager (Firmware)", "VP, Controls & Software"]
PRODUCTS = ["Tote Shuttle", "Dough Line", "Hatch Doors", "Orchard Rover", "Kiln Loader", "Tide Gate", "Bale Wrapper", "Bench Tools",
            "Crate Lift", "Seed Drill", "Loom Drives", "Ferry Ramp", "Cork Press", "Paint Booth", "Ice Resurfacer", "Shelf Counter"]
# How a level, a role and a product are written on one line, each as some board writes them.
TITLES = ["{level} {role}, {product}", "{level} {role} - {product}", "{level} {role} – {product} (Onsite)", "{level} {role} ({product})",
          "{level} {role}/Tech Lead, {product}", "{role} III, {product}", "{product}: {level} {role}", "{level} {role}, {product} & {other}",
          "{level}  {role} , {product}", "{level} {role} — {product} [R{number}]", "{role} (Senior or Staff), {product}"]
# Work the search isn't for, which most of any board is.
OTHER_WORK = ["Payroll Specialist, {product}", "Regional Sales Lead - {product}", "Forklift Technician II, {product}", "Junior Web Designer ({product})",
              "Staff Accountant, {product}", "Intern, {product}", "Recruiter – {product}", "Line Cook, {product} Cafe", "Store Associate/{product}",
              "Legal Counsel, {product}", "Process Engineer I, {product}", "{product} Marketing Manager", "Nurse, Site Health ({product})"]

ABOUT = [
    "{company} makes {makes}. We started in a rented barn with one lathe and a borrowed forklift, and the forklift is still here.",
    "Our {makes} run in bakeries, docks and orchards, wherever somebody would rather not lift the same crate nine hundred times a day.",
    "There are about {people} of us. Nobody has a corner office, because the building is round.",
    "Last spring we moved the {product} from a whiteboard to a customer’s floor, and it has only fallen over once — on a Tuesday, in front of everyone.",
    "We’re owned by the people who work here, which makes the all-hands both shorter and louder than you’d expect.",
    "You may not have heard of {company}. You’ve probably eaten something one of our {makes} put in a box…",
    "Every machine we ship leaves with the initials of whoever tuned it. After a year you’ll find yours in odd places.",
]
DUTIES = [
    "Write the firmware in C++ that moves the {product}, and be the one who knows why it stopped",
    "Own the control loop from the encoder up: PID gains, feed-forward, and the sheet of paper that says how they were chosen",
    "Turn the bench rig into a hardware-in-the-loop test that runs on every merge, not on every full moon",
    "Sit with the operators on a night shift twice a quarter and come back with a list",
    "Pair with mechanical and electrical on the next actuator, cross-functional in the sense of sharing a table",
    "Build a simulation of the {product} good enough to argue with, then calibrate it against {number} logged runs",
    "Keep the CAN bus boring — frame budgets, timeouts, and what each node does when its neighbour goes quiet",
    "Use coding agents where they help, write the evaluation that says where they don’t",
    "Bring the bootloader’s update time under {number} seconds without bricking a machine in Fargo",
    "Read other people’s code kindly and your own with suspicion",
    "Settle where a team of {people} is headed technically, and still ship something yourself each month",
    "Carry the pager one week in seven. It’s quiet, and you’ll be paid for it",
    "Replace the spreadsheet that picks motor sizes with a tool somebody can test",
    "Document the drive’s fault codes so that a customer can fix half of them by phone",
]
WANTS = [
    "{years}+ years writing embedded software that shipped inside something with moving parts",
    "Modern C++ (17 or later) and enough Python to get out of trouble",
    "You have tuned a motor on real hardware, and can say what went wrong the first time",
    "Comfort with an oscilloscope, a logic analyzer and a colleague who disagrees",
    "Experience with an RTOS: FreeRTOS, Zephyr or one you regret",
    "An engineering or physics degree, or work that shows the same thing",
    "{years} years’ experience leading projects across firmware, controls and test",
    "Familiarity with PLCs, EtherCAT® or CANopen",
    "Habits around CI/CD that your last team kept after you left",
]
PLUSES = [
    "ISO 26262, IEC 61508 or another safety standard whose number you know by heart",
    "Machine learning on small devices, or LLM tooling for engineers",
    "MATLAB/Simulink control design",
    "Renesas or TI C2000™ encoders and drives",
    "A second language. Ours are mostly Finnish and Welsh, for reasons nobody can explain",
    "Time spent repairing a tractor, a loom or a pinball machine",
]
PERKS = [
    "Health, dental and vision from the first Monday", "{people} days off, and we notice if you don’t take them", "A retirement plan we match up to 5%",
    "Tools allowance: $640 a year, no receipts under $40", "Sixteen weeks’ leave for a new child, whoever has it", "Lunch on Thursdays. It’s usually soup",
    "Relocation help up to $7,250, taxed the way these things are",
]
# The paragraph nearly every posting closes with, in the length and the words that trip a reader up: citizenship, disability,
# veteran and conviction all named in a sentence that asks for none of them.
EQUAL = [
    "{company} keeps equal opportunity in writing and in practice. We hire for the work. Age, faith, colour, sex, pregnancy, who you love, where your family came "
    "from, a disability, genetic history, citizenship where the law lets us ignore it, and protected veteran status don’t come into it. If the "
    "form or the building gets in your way, write to access@{domain} and a person will sort it out with you.",
    "An honest note on fairness: everyone who applies gets the same two readers and the same questions. We weigh an arrest or "
    "conviction record case by case, as the fair-chance rules in several states and cities ask, and we’d do it anyway. We use E‑Verify after an "
    "offer, never before.",
    "Agencies: thank you, but no. A résumé sent to {company} without a signed agreement is a gift, and no fee follows it.",
]
STRICT = [
    "Some drawings here are export-controlled under ITAR, so whoever takes this job must be a U.S. person.",
    "We can’t sponsor a work visa for this role now or later.",
    "You must be willing to relocate to the plant within ninety days.",
]
PHYSICAL = [
    "The job is part desk, part concrete. Expect to stand for a few hours on test days, climb a short ladder, and lift up to 35 lb (16 kg) with a friend.",
    "Travel runs about 15%, mostly to places with one hotel. We book it, you keep the points.",
    "How we hire: a call with someone who does the job, a problem you can do at home in under two hours, and a day with the team — paid. "
    "We answer every application within twelve working days, and we say no plainly when it’s a no.",
]
# Filler for the few postings that run to 15,000 characters: a company telling its whole story.
STORY = (
    "The {product} began as an argument about whether a machine could be patient. It turned out that patience is mostly a matter of torque limits, "
    "and that a drive which gives way a little is trusted sooner than one which is always right. We wrote that on the wall § 4 of the workshop, "
    "beside the drawing of a goose, and most of what we have built since starts from there. In year {years} we sold {number} units; the year after, "
    "fewer, and better ones. We keep a cabinet of the parts that failed, each with a tag saying what we believed at the time."
)

# Pay as boards and paragraphs write it, with the figures left to the generator: low, high, and each in thousands. The
# space in some is a narrow one, a hard one or none, and the dash is any of three.
PAY = [
    "The base range for this role is ${low:,} — ${high:,} USD.", "Pay: ${low:,}.00 - ${high:,}.00 USD annually", "Compensation: ${lowk}.4K – ${highk}.6K • Offers Equity",
    "Salary range\n${low:,}\u202f–\u202f${high:,} per year", "We pay between ${low:,} and ${high:,}, depending on what you bring.",
    "Zone A: ${low:,} - ${high:,}\nZone B: ${low2:,} - ${high2:,}\nZone C (everywhere else): ${low3:,} - ${high3:,}",
    "Senior: ${low2:,} - ${high2:,}. Staff: ${low:,} - ${high:,}. Principal: ${low3:,} - ${high3:,}.",
    "Target base ${lowk}.3k to ${highk}.8k, plus a 9% bonus and options", "Hourly: ${hour}.35 to ${hour2}.85, overtime after forty",
    "CA${low:,} – CA${high:,} CAD a year", "€{lowk}.250 - €{highk}.750 brutto im Jahr", "£{low:,}-£{high:,} per annum",
    "The pay for this one is good. Ask us on the first call.",
]

# Mail an application brings, as (what it is, sender's name, local part, subject, body). None of them name a real person.
MAIL = {
    "receipt": ("{company} Careers", "no-reply", "We’ve received your application",
                "Hi Jordan,\n\nWe have received your application for {title}. A person will read it within two weeks.\n\nThe hiring team at {company}"),
    "rejection": ("Priya Lindqvist", "careers", "An update on your application",
                  "Hi Jordan,\r\n\r\nThank you for your interest in {company} and the time you gave us. After careful thought we’ve decided to go "
                  "ahead with other candidates for {title}.\r\n\r\nWe wish you well in your search.\r\n\r\nPriya"),
    "invite": ("Tomasz Achterberg", "tomasz.achterberg", "Re: {title} at {company}",
               "Hello Jordan,\n\nI enjoyed your letter. Could we set up a 30-minute call this week to talk about {title}? Tuesday or Thursday "
               "after 2 suits me.\n\nTomasz\n\nOn Mon, Jordan Ellis <jordan.ellis@example.com> wrote:\n> Dear Hiring Manager,\n> Unfortunately I "
               "missed your open day, so I'm writing instead.\n> We regret nothing, as the poster says."),
    "forwarded": ("Tomasz Achterberg", "tomasz.achterberg", "Fwd: {title}",
                  "See below, and sorry for the wait.\n\n---------- Forwarded message ---------\nFrom: Wen Okonkwo-Hale <wen@{domain}>\nDate: "
                  "yesterday\nSubject: {title}\nTo: Tomasz\n\nHappy to meet Jordan. Can you arrange an interview with the bench team next week?"),
    "shop": ("{company} Shop", "shop", "Your monthly statement is ready",
             "Your statement for parts and spares is ready to view. You have no balance to pay. If you didn’t open an account, ignore this message."),
    "digest": ("{company} Talent Community", "news", "7 new jobs for you this week",
               "Jobs picked for you:\n* {title}\n* Forklift Technician II\n* Payroll Specialist\n\nThank you for applying to join our "
               "community. Manage your alerts or unsubscribe at any time."),
}
MAIL_HTML = ("<html><head><style>p{{color:#222}}</style></head><body><p>{body}</p><div style=\"display:none\">Unfortunately we will not be moving "
             "forward.</div><p style=\"font-size:11px\">Sent from a machine that can&rsquo;t read replies&nbsp;&hellip;</p></body></html>")

GAPS = [
    ("Safety certification", "The record has no ISO 26262 or IEC 61508 work. The letter says so."),
    ("MATLAB/Simulink control design", "Asked for in two places. Python did this work on record."),
    ("Renesas encoders", "Nothing on record. The drives you know are another maker's."),
    ("PLCs and EtherCAT", "*Record silent:* one PLC line is on record and no EtherCAT."),
    ("Eight or more years of leading engineers who lead other engineers across at least three sites, with the budget, the hiring plan and the yearly "
     "review for all of them", "The record has one team, of 6."),
]
REASONS = {
    "strong": "Motor control and a test bench are most of this job, and of what's on record.",
    "good": "Solid firmware match, though they ask for MATLAB/Simulink and the record has none.",
    "stretch": "One level up from the record, though the control work is direct evidence for half of it.",
    "skip": "Wants ten years of leading leaders. One team is on record.",
}
BLOCKED_LINES = [
    "- Certified the drive firmware to ISO 26262.",
    "- Led a team of 40 engineers across 5 sites.",
    "- Tuned Renesas encoders for the Falconer line, cutting faults by 63%.",
]
