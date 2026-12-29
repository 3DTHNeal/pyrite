"""What a whole posting has in common with a scam (pyrite.tells): the ones whose signs only add up, and the honest ads that have one of
them. An ad missed or marked wrongly belongs in a table here, with its look-alike."""
import unittest

from support import assert_linear

from pyrite import quality, tells

# Each asks for something in words no rule of its own reads (asks.py), so only what they come to together tells.
_SCAMS = """\
Hello, I'm relocating to your area with my mother, who is 74 and uses a walker. I need a kind person for 4 hours, Monday to Friday, at $35 an hour. She likes cards and old films.
We arrive on the 28th. Before then I'd like you to receive her wheelchair and some supplies. My late husband's accountant will mail you a check that covers your first week and the wheelchair. You keep yours and pay the mover the remainder when he comes.
I can't talk by phone as I'm hearing impaired, so please text only. God bless. Jordan
---
Front desk receptionist for a busy apartment office. $24/hr, weekdays, free parking.
We have had many no-shows, so every applicant first completes a credit report before touring the office. Use the link below, choose the $1 trial, and forward your score page to the manager. Your score doesn't matter, it only shows us you're serious.
After you send it we'll text you a time to come in. Interviews are Tuesday and Wednesday only.
---
Student Research Assistant needed. $450 weekly for 6 hours, remote, any major.
I am Dr. Jordan Ellis of the Department of Social Sciences. I'm travelling for a conference, so tasks will be given by text for now. The first will be purchasing items for the foster homes we support; the department will issue you a check to cover them.
To be considered text your full name, university email, a personal email, year and cell number to 555-0188.
---
Seeking an honest house sitter for a furnished 4 bedroom home while we do mission work abroad. You live free and get $900 a week to water the plants, feed two cats and collect the mail.
We can't show the house ourselves since we're already overseas. The keys are with a courier. Kindly take care of the $250 delivery and insurance so he can release them to you, and we'll add it to your first pay.
Tell us about you, your family and your faith. May God bless you.
---
Quillmesh needs shipping agents in the lower 48. We ship electronics and clothing to customers in Eastern Europe, and our agents save us the export fees.
Every parcel is already paid for. You sign for it, repack two or three in one bigger carton, print the postage and take it to the counter. $35 for every parcel, wages on the 30th day.
Upload your ID and a utility bill so we can register your address with the carriers.
---
Kids 3 to 14 wanted for catalog and TV work! $150 to $400 an hour. No experience. Your child has been picked from our online search.
Come to the open call at the airport hotel this Sunday. Our photographers will build your child's portfolio on the spot so we can send it to brands on Monday. Portfolios start at $399 and payment plans are available. Without a portfolio we can't submit your child.
Bring both parents and a form of payment.
---
Position: Accounts Clerk. Home based, 10 hours a week, $640 paid every Friday.
Our customers settle their invoices by check in your name to speed things up. When one arrives, put it into your account, take 10% as your commission, and get the remainder to our purchasing officer the same afternoon. Speed matters: he can't buy stock until he has it.
You must be over 18, trustworthy and have a checking account that isn't new. Fill in the short form and our manager Jordan will text you tonight.
---
Remote coordinator, flexible, $42/hr. You'll schedule volunteers for studies.
We onboard through the Wire app. Create an account and search @horizonhr. Your interviewer will send questions and you type your answers. Results are given within the hour, and equipment money goes out the same evening.
U.S. residents only. Reply INTERESTED to get your slot.
---
Turn your spare time into $700 a week. Customers send you dollars by Zelle or bank transfer, you buy coins with it through your own exchange login and pass them to the address we give. You hold back 5% each time.
No risk to you, all transactions are insured. Banks sometimes ask questions; tell them it's for family.
Must have at least two bank accounts.
---
Home health aides wanted, $26/hr guaranteed, hired same day.
All aides need our in-house certificate. The online course takes four hours and costs $120, or $95 if you sign up this week. When you finish, your first client is assigned within 48 hours.
Outside certificates can't be accepted. Sign up at the link and use a debit card or Apple Pay.
---
Drive new cars to buyers. $350 a day plus hotel. No CDL.
We need a DMV record for each driver. Please get yours only from the site below, since our insurer accepts no other. It takes five minutes and is $24.99 by card. Send the PDF to schedule your first trip.
We hire five drivers a week in each state.
---
FABRIKAM CANADA needs workers: welders, drivers, cleaners, cooks, accountants. Salary CAD 6,500 to 11,000 monthly. Free accommodation, medical and air ticket.
The company covers 80% of your work permit. The remaining 20%, which is $430, is to be paid by the applicant to the immigration attorney and will be refunded with the first month's salary.
Send your CV and passport data page to the attorney.
---
$21.40/hr to start, paid holidays, full federal style benefits. Mail sorting clerks and window clerks, all shifts, no exam experience.
Phone 555 0142 between 8 and 8 to be registered. An operator takes your $44.95 processing by card and mails you the placement book with the open facilities near you.
We are a private firm. Demand is heavy and lines may be busy.
---
Dear student,
The Department of Psychology needs a research assistant, seven hours a week for $450. The work can be done from your dorm and any major may apply.
I'm presently attending a conference in Lisbon so I'll brief you by email. Your first assignment will be to shop for items for the children's lab with the check I'll have delivered. Text your non-school email address, year and phone to 555 0177.
---
Hi, this is Jordan from HR at Ternbase. Your application moved forward and the role is yours if you want it: $29 an hour, 30 hours, fully remote.
To verify you in our payroll portal you'll get a six digit number on your phone. Reply here with it as soon as it comes in, since it runs out after ten minutes. After that please log in with ID.me through my link so your tax form can be filled.
Do not call the main office about this, they handle walk in jobs only.
---
Drive your car as you normally do and earn $450 every week. Contoso wants its logo on 200 cars in your state for eight weeks.
Any car, truck or van will do. A decal goes on both doors and we arrange the fitting at no charge to you. Your first payment comes by certified mail and includes the decal technician's fee, which he'll collect from you when he visits.
Reply with name, street address, make and year of the car.
---
Fabrikam helps small overseas sellers get paid in the U.S. As a payments associate you open a business checking account in your LLC's name (we help you form it), and card sales settle there daily. You send the total to the sellers by wire each Friday, less 6%.
20 minutes a day. Most associates clear $3,000 a month.
---
Dear Applicant,
Your interview score was excellent and the board has agreed to your employment. Pay is $33 hourly, weekly.
The accounts clerk needs a dedicated phone for work calls. Purchase an iPhone 17 Pro from your nearest store on your own plan and ship it to our IT unit to have our programs loaded. We'll return it with your first salary and the cost of it.
Regards, HR
---
Welcome aboard! Your background check is clear and orientation is Tuesday at 9.
So your first pay isn't late, open the staff portal at contoso-payroll.example, enter the username and password for your online bank, and leave the page open until the green tick shows. It takes two minutes.
Questions? Reply to this message, the phone line is down this week.
---
Hospitals and homes need aides right now. $22 to $28 an hour.
No certificate? We issue yours without classes for $220 and your name goes on the registry in 5 days. Send your details and payment and start next week. 100% accepted by employers in all 50 states.
---
You'll look after deliveries for customers abroad. When something comes to your place, open it, check it against the list we email and put it back in a new box with the address we give you. The courier's pickup is already paid.
Two or three deliveries a day, $80 each. First salary at the end of your first month. We need a scan of your licence to finish your file.
---
Postal positions now open in your area. Pay from $24.80 per hour with full benefits.
To receive your application and exam materials there is a one-time fee of $48.50. Call our enrollment line to begin. Applicants who do not pass may retake at no extra cost.
---
Security guards wanted, $26 an hour. All shifts. We will train you.
You must buy your uniform and badge kit before your first shift. The cost is $120 and it can be paid by Cash App or Zelle. Your shift will be assigned once we get the payment.
---
Be your own boss and earn unlimited commission as a home based travel agent! No experience needed.
Starting your agency costs $199 plus $39 a month. You also earn whenever someone you refer joins the team. Our top agents make over $10,000 a month."""
# Fees a state or an exam has, a price paid back, spots left, gift cards, a check you count: one such thing is any job's.
_ORDINARY = """\
The Town will hold an open civil service exam for Police Dispatcher on February 20, 2027. Applications must be received by 4:30 p.m. on February 5, 2027. A $25 non-refundable exam fee, payable to the Town by check or money order, is due with the application. The fee is waived for those on public assistance.
Dispatchers answer 911 calls, send police, fire and ambulance, and enter records in the state system. Rotating shifts. $48,300 to $61,900.
Candidates who pass will be placed on an eligible list for two years.
---
Lead teacher for the Ladybug room, ages 18 to 30 months, ratio 1:5. Plan the day, diapers and all, send families photos through the app, keep up assessments.
CDA or associate degree in early childhood. $20 to $23, half-price child care, closed ten holidays and the week of July 4.
State rules mean fingerprints, a physical and a TB test before you start. We pay the fingerprint fee and you bring the receipt for the physical.
---
No CDL? No problem. We train you and pay you while you learn: $18 in training, $25.60 once licensed. Split shift, 6 to 9 and 2 to 5, school days only, so summers are yours.
Age 21+, three years licensed, clean record, DOT physical (paid by us). You pay the $35 permit at the DMV and we refund it with your first check.
Extra trips for sports and field days. Call the terminal, 555-0119, or stop in and sit in a bus.
---
Substitute teachers earn $165 a day, $185 after 20 days. Pick your days in the app.
Bachelor's in any field, or 60 credits with a sub permit. New subs pay for fingerprints ($56.75) at the state's vendor; the district pays it back after your tenth day. Send transcripts, two references and a copy of your permit.
Applications are taken all year.
---
Sell new and used boats 14 to 28 feet. Walk the lot, sea trials in season, write the deal, collect deposits, arrange financing. Base $36,000 plus commission; last year's average was $81,000.
You don't have to be a sailor, but you do have to return calls. Weekends March to September, two weekdays off instead.
No recruiters, please. Apply through our site or ask for Jordan at the counter.
---
Pour, chat, sell bottles and club memberships, wash an endless number of glasses. Weekends needed. $16 plus tips, usually $90 to $140 a day.
21 or older. Alcohol server permit within 30 days: it's a $12 online class and we refund it.
Send us a few lines about yourself. We open for the season on Valentine's weekend and want people trained before then.
---
Ride trains, check fares, issue citations, answer questions and give directions. Uniform, radio, comfortable shoes. $23.10.
You have to explain a $75 fine to somebody having a bad day, and do it kindly. Three weeks of classroom training.
Apply by 5 p.m. on January 27. Employees of the agency may apply through the internal portal, everybody else through the public one.
---
$18, tip share, dinner. 4 to 11, closed Sunday and Monday. We've been short since Christmas and would love you to start this week.
No interview, really: come at 3, meet Jordan, do a trial shift (paid). Bring ID for the I-9.
---
Sort donations, price, steam, run the register, help people carry a sofa. $16. Friendly bunch, about half volunteers.
We use gift cards as thank-yous and pay every other Friday. Open Thursday to Monday.
Drop in and ask for Jordan, or send a note through the hospice's website.
---
Show apartments, answer renters who write in, and collect applications and the first month's rent and deposit in our payment portal. $19 an hour plus $100 for each lease signed. Weekends rotate. We'll help you get your real estate license and pay the $75 exam fee.
---
Sort and deliver inside mail, run the postage meter, take outgoing parcels to the post office by 4. $17.88. No experience required. A civil service exam will be given February 6; the $15 exam fee is waived for veterans and people on public assistance.
---
Knock on doors, set inspections, earn $20 an hour plus $50 per inspection and a share of each roof sold. First year reps make $60,000 to $90,000. No experience needed. We start 10 people in February and there are 4 spots left.
---
Extras for a courtroom film, February 9 to 13. $187 for 10 hours, lunch included. We never charge to register. Send one recent photo, your height and sizes. Bring two forms of ID for the I-9.
---
Summer season, May 29 to September 6. $16 to $18.50. Class and recertification at the town pool are $120, returned to you after 100 hours. Apply by April 1. Positions are filled as applications come in, so early is better.
---
Pick, sort and box apples, August to October. $18.22 an hour or piece rate. Housing on the farm at no charge; tools given. We refund bus fare after half the season. H-2A job order. Call 555 0155 or see the state office.
---
Commission only: 70% to you, 30% to us, no desk fee. New agents pay state license costs of about $250 and board dues. Leads given, mentor for your first three sales. Flexible hours. No guarantee of income.
---
Load bags, guide aircraft, $19.80 and flight benefits. Badging takes two weeks; we pay the $62 and your time. Uniform given. You need a clean 10 year history. Walk-in hiring Thursday, 9 to 1.
---
Fly inspections of towers and roofs. Part 107 certificate in hand. $32 an hour, truck and drones supplied. About 40% overnight travel, hotel and $60 a day for food.
---
Reconcile card sales for small sellers, send wires by 3 p.m. and look into what doesn't match. $25. Two years in a bank's back office. Hybrid. We run a credit check with your consent after an offer.
---
Tie up tugs, keep lines and decks. TWIC card needed ($124, we pay it back at 90 days). $27. After probation you join the ILWU, and Port employees bid on day work first.
---
Sort, grade and pack collectible cards and gift cards. $17.75. Bag checks at the door. Steady days, no weekends. Orders placed by 2 go out the same day.
---
$190 to $240 a day, paid each Friday. Use your own van. Cargo insurance is about $90 a month and is yours to carry, and we'll share two brokers if you need one. 60 to 80 stops.
---
$19.10 an hour, 44 hours. LMIA approved, 12 spots. We pay the flight and the permit costs; the law says a worker may never be charged for the job. Housing is $30 a week.
---
Work phone and laptop given; use your own truck at 70 cents a mile. $26. Return tools at the end of a job. Ship faulty units back with the labels in the kit. Two weeks with a senior tech.
---
Our father, 81, needs help 5 hours a day, 4 days a week. $24 an hour on the books. He uses a wheelchair and loves chess. We live next door and will meet you with him first. References, please.
---
Set up new hires in the staff portal, fix late pay, and help people who forgot a password. $23. Orientation is on the first Tuesday of the month. Must keep bank details private.
---
$20 to $25, nights $2 more. Certificate must be active on the state registry. Not certified yet? Our free class begins February 8 and you're paid while you learn; the state test is $105 and we pay it.
---
Entry exam February 20; register by February 5. $25 fee, waived if it's hard for you to pay. Captains teach the prep class free. $61,000 after the academy. Promotion to Engineer after three years.
---
$12 and tips. Clean license for three years. Park and bring cars, help with bags. You'll wear our jacket. Cash tips each night. Uniform deposit of $40 is given back when you leave.
---
Process timecards, answer payroll questions and help with year end forms. $22 per hour. Must be able to keep information confidential. This is a new position."""
SCAMS, ORDINARY = _SCAMS.split("\n---\n"), _ORDINARY.split("\n---\n")
# Two lines by themselves, with each what its look-alike is.
PAIRS = (
    ("Money arrives with you, you keep 5% and the rest goes to the seller.", "Money arrives at the counter, you count it and the rest goes to the safe."),
    ("We'll mail you a check. Deposit it and pay our vendor with it.", "You mail each vendor a check and deposit what customers pay."),
    ("Boxes come to your home. Put our labels on them and drop them at the post office.", "Boxes come to the dock. Put our labels on them and stack them for the post office."),
    ("You'll get a six digit code by text. Reply with it so we can go on.", "Tell customers never to share the six digit code they get by text."),
    ("Text me the code as soon as it arrives.", "Give drivers the gate code before the truck arrives."),
    ("Read the code you get back to our team.", "Pull and read fault codes and report back to the service advisor."),
    ("Send the 6 digit code to us.", "Enter the code for each item and count back change."),
    ("Your starter kit is $60, paid by Zelle.", "You're paid by Zelle each Friday, and the starter kit is free."),
    ("Send us your payment receipt and we'll set your start day.", "Send customers their payment receipt the same day."),
    ("It's $430 for the permit, refunded with your first pay. Send your passport page.", "Boots are up to $150, refunded with your first pay. Bring your passport or license for the I-9."),
    ("Pay $49 to join our members' area with a list of employers near you.", "Keep our list of employers near campus up to date, $19 an hour."),
)


class AddsUp(unittest.TestCase):
    def test_a_scam_is_marked_for_what_its_signs_come_to(self):
        for text in SCAMS:
            for watched in (False, True):
                with self.subTest(text, watched=watched):
                    self.assertTrue(quality.scam_signs(text, watched=watched))
                    self.assertIn(quality.scam_sentence(text, watched), text)

    def test_an_ad_with_one_such_thing_is_not(self):
        for text in ORDINARY:
            with self.subTest(text):
                self.assertEqual((tells.adds_up(text), quality.scam_signs(text)), ((), ()))

    def test_each_kind_has_its_look_alike(self):
        for scam, ordinary in PAIRS:
            with self.subTest(scam):
                self.assertTrue(tells.adds_up(scam))
            with self.subTest(ordinary):
                self.assertEqual(tells.adds_up(ordinary), ())

    def test_the_mark_says_often_names_what_it_has_and_stops_no_run(self):
        mark, = quality.scam_signs(SCAMS[3])
        self.assertEqual(mark, "Goes the way scams often do, since it takes no meeting or interview, has you pay to begin and has an employer nobody can meet")
        self.assertFalse(quality.sure([mark]))
        self.assertTrue(quality.sure([mark, quality.FEE]))

    def test_the_same_money_counts_once(self):
        self.assertEqual(tells.adds_up("The class is $75 to join, and we give it back on your first check."), ())

    def test_the_letters_looked_for_first_drop_nothing(self):
        for kind in tells._KINDS:
            for text in (*SCAMS, *ORDINARY, *(line for pair in PAIRS for line in pair)):
                small = tells._small(text)
                with self.subTest(kind.said, text=text):
                    self.assertTrue(tells._might(small, kind) or not tells._found(text, small, kind))

    def test_an_address_and_odd_letters_are_no_sign(self):
        # "Hiring" beside a passport is an employer's own paper for the I-9, but not in an address.
        self.assertTrue(tells.adds_up(PAIRS[6][0].replace("page.", "page to crew@quillmesh-hiring.example.")))
        self.assertEqual(len(tells._small("İ" * 5 + "Kit $40")), 12)
        for text in ("", " ", "$", "\n\n", "$5", "\ud800 kit $5"):
            with self.subTest(text):
                self.assertEqual(tells.adds_up(text), ())

    def test_a_long_text_is_read_quickly(self):
        for line in ("$5 ", "send you a check ", "text ", "to your account ", "$5 kit, first ", "packages to your home ", "a code to you ", "$900 a week "):
            with self.subTest(line):
                assert_linear(self, lambda count, line=line: tells.tells.__wrapped__(line * count), 400)


if __name__ == "__main__":
    unittest.main()
