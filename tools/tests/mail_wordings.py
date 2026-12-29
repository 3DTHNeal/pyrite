"""The family of rejection and receipt wordings (#752), as whole mails: (subject, text, what it should be read as).

`test_mailtext` holds `reply_kind` to them, and `test_inbox` holds the mail check to dropping no rejection. Every mail
is made up, in the wording hiring systems and recruiters use. "" is mail the rules needn't settle: it's shown, with no
label. Add a new wording here, with one on the
other side that it mustn't catch, before changing a rule for it.
"""
import support  # noqa: F401  Points PYRITE_HOME at a throwaway workspace before anything from pyrite loads.

from pyrite.mailtext import RECEIPT, REJECTION, RESPONSE

YOURS = "Your application to Contoso"
INTERVIEWED = "Your interview with Contoso"
APPLIED = "You have successfully applied to Contoso!"

REJECTIONS = (
    (YOURS, "Thank you for applying to Contoso. We have filled this position with another candidate.", REJECTION),
    (YOURS, "Thank you for applying. We are unable to move forward with your candidacy.", REJECTION),
    (YOURS, "Thank you for applying to Contoso. After careful consideration, we have decided to move ahead with candidates whose "
            "experience more closely aligns with our needs.", REJECTION),
    (YOURS, "Hi Alex, we won't be moving forward with your application at this time.", REJECTION),
    (YOURS, "Hi Alex,\n\nThanks for your application. We won’t be progressing it any further.\n\nThe Contoso team", REJECTION),
    (YOURS, "Your application was not selected for further consideration.", REJECTION),
    ("Thank you for applying to Contoso", "Thank you for applying. The role of Staff Firmware Engineer is no longer available.", REJECTION),
    (YOURS, "Thanks for your interest in Contoso. We've decided to go in a different direction for this role.", REJECTION),
    (YOURS, "We have reviewed your application and are not able to offer you an interview on this occasion.", REJECTION),
    (YOURS, "Thank you for taking the time to interview with us last week. The team enjoyed the conversation, but we've chosen to "
            "proceed with another candidate.", REJECTION),
    (YOURS, "Thank you for applying. We won't be moving forward at this time, but if you see another role that fits, we hope you'll "
            "apply again.", REJECTION),
    (YOURS, "We received your application and gave it a careful review. You haven't been shortlisted for this role.", REJECTION),
    (YOURS, "Thank you for submitting your application. At this time we are pursuing applicants who more closely match the "
            "requirements of the role.", REJECTION),
    (YOURS, "Thank you for your application. We're sorry to let you know that we can't take it to the next stage.", REJECTION),
    (YOURS, "We appreciate the time you put into your application. We are not moving forward with your candidacy.", REJECTION),
    ("Application update", "Hello Alex, your application for Staff Firmware Engineer was unsuccessful on this occasion. We received a "
                           "very high volume of applications.", REJECTION),
    ("Contoso: Staff Firmware Engineer", "Thanks for applying. We have closed this requisition and are no longer hiring for the role.", REJECTION),
    (YOURS, "Thank you for applying to Contoso. While your background is impressive, it isn't the right fit for this role.", REJECTION),
    (YOURS, "Thank you for applying. Your qualifications do not match what we are looking for at this time.", REJECTION),
    (YOURS, "Thank you for your interest in the Staff Firmware Engineer position. We have made the difficult decision not to\nmove your "
            "application forward to the interview stage.", REJECTION),
    ("An update from Contoso", "We've reviewed your application. We will not be progressing your application to interview.", REJECTION),
    (YOURS, "Thanks again for speaking with Sam on Monday. We have offered the position to someone else, who has accepted.", REJECTION),
    ("Thank you for your interest in Contoso", "Thank you for your interest in Contoso. Another applicant has been selected for this "
                                               "position. We'll keep your resume on file.", REJECTION),
    (YOURS, "Thank you for applying. Following review, your application will not be taken forward. We wish you every success in your "
            "job search.", REJECTION),
    (YOURS, "Unfortunately, on this occasion you have not made it through to the next round.", REJECTION),
    (YOURS, "We regret to inform you that we are proceeding with other applicants. Due to the high volume, we can't give individual "
            "feedback.", REJECTION),
    # Another language, and a kind no rule could name: shown, with no label.
    ("Ihre Bewerbung bei Contoso", "Vielen Dank für Ihre Bewerbung. Leider müssen wir Ihnen mitteilen, dass wir uns für einen anderen "
                                   "Bewerber entschieden haben.", ""),
    (YOURS, "Thank you for applying to Contoso. The hiring team has paused the search and won't be reading more resumes this year.", ""),
)

RECEIPTS = (
    # The third column is "" for the one that says nothing a rejection wouldn't.
    ("Thank you for applying to Contoso", "Thank you for applying to Contoso! We've received your application and will review it soon.", RECEIPT),
    (YOURS, "We have received your application for Staff Firmware Engineer. If your experience matches, a recruiter will reach out to "
            "schedule an interview.", RECEIPT),
    (YOURS, "We’ve received your application. We’ll be in touch if it’s a match.", RECEIPT),
    (YOURS, "Thanks for applying! Your application has been received and is under review. Someone will contact you about next steps.", RECEIPT),
    (YOURS, "Your application was successfully submitted. Only candidates selected for an interview will be contacted.", RECEIPT),
    (YOURS, "We received your application. Unfortunately, due to the volume we receive, we can't reply to every applicant.", RECEIPT),
    (YOURS, "Thank you for submitting your application. We regret that we are unable to respond to each candidate individually.", ""),
    ("Application received", "We've got your application. Candidates who are not selected will be notified by email.", RECEIPT),
    ("Application confirmation", "This confirms we received your resume. Please don't reply to this email, which isn't monitored.", RECEIPT),
    (YOURS, "Your application has been submitted. You can track your application in your candidate home.", RECEIPT),
    (YOURS, "Thank you for your application. Our recruiting team will carefully review your qualifications and will let you know "
            "whether you have been selected to move forward.", RECEIPT),
    (YOURS, "We have received your application and our team is reviewing it. If your background\nis a match for the role, we will "
            "schedule a phone screen.", RECEIPT),
    (YOURS, "Your application is in! What happens next: our team will review your resume. Should there be a fit, you'll be invited to "
            "interview.", RECEIPT),
    ("Thank you for your interest in Contoso", "We're reviewing your application and will be in touch about possible next steps.", RECEIPT),
    (YOURS, "We received your application. We will not consider your application for other roles unless you ask us to.", RECEIPT),
    (YOURS, "This is an automatic message to confirm that your application was received. If you do not hear from us within four weeks, "
            "you have not been selected.", RECEIPT),
    ("You have successfully applied to Contoso", "", RECEIPT),
    ("Thank you for applying to Contoso", "Hi Alex,\n\nThank you so much for applying to Contoso.\n\nKind regards,\nThe Contoso Team", RECEIPT),
    ("Application received", "Thanks for your application!\nThis is an automated message, so please do not reply.", RECEIPT),
    ("Thank you for applying to Contoso", "We received your application. Could you call me tomorrow?", ""),
    # Its thanks lead somewhere, so its subject alone doesn't say what it is.
    ("Thank you for applying to Contoso", "Thank you for applying. The team is on a break until May.", ""),
    ("Thank you for applying to Contoso", "Thanks for applying, but the team is on a break until May.", ""),
    ("Verify your email", "Use this code to finish creating your candidate account.", RECEIPT),
    # A hiring system's word to everyone, under a subject that says as much.
    (APPLIED, "Hello Alex, Thank you for your interest in the Staff Firmware Engineer opening with Contoso, Inc. You have joined a highly "
              "competitive field of applicants, so we will respond only to those whose qualifications best match our openings. We appreciate "
              "your interest. We invite you to complete the tax credit survey here https://survey.example/start?id=7", RECEIPT),
    # The other side: under the same subject, someone who asks something, turns you down or says who to write to.
    (APPLIED, "Which of our two sites suits you? Write to me directly.", ""),
    (APPLIED, "I run the firmware team. Please give me a ring on 555 0100 tomorrow.", ""),
    (APPLIED, "You do not meet the minimum requirements.", ""),
    (APPLIED, "Please complete the questionnaire within 48 hours.", ""),
    ("Your application was not successfully submitted", "A page is missing. Finish it by Friday.", ""),
    (APPLIED, "Unfortunately, we have decided not to move forward with your application.", REJECTION),
    (APPLIED, "Thank you for applying. We'd like to meet you on Thursday.", RESPONSE),
    # The same words under a receipt's subject, with something after them that's meant for you.
    (APPLIED, "We will respond only to those whose qualifications best match our openings. Yours do: ring me on 555 0100.", ""),
    (APPLIED, "I will write to applicants whose experience is a match, and yours is. Send me your portfolio.", ""),
    (APPLIED, "We will reply to candidates whose skills match. You do not meet the minimum requirements.", ""),
    (APPLIED, "We will only respond to those whose qualifications best match our openings. Please complete the questionnaire "
              "within 48 hours.", ""),
    ("The firmware role", "We will respond only to those whose qualifications best match our openings. Ring me on 555 0100.", ""),
    # How they interview everyone is nothing about yours.
    ("Thank you for applying to Contoso", "Thanks for applying! We have received your application for the Staff Firmware Engineer role. This is "
     "an automated message. For better understanding of how Contoso conducts interviews on a global scale, take a look at this handbook page.", RECEIPT),
)

# A receipt's own words with something asked of you beside them, or with news that's yours alone: shown, with no label, since
# a receipt is never seen.
RECEIVED = "Thank you for applying. We received your application for Line Lead."
ASKED_IN_A_RECEIPT = (
    ("Thank you for applying to Larkspur Foods", f"{RECEIVED} To continue, please complete the online assessment at https://tests.example/9f2 by "
                                                 "Friday, January 1. Applications without it are not reviewed."),
    *((YOURS, f"{RECEIVED} {asked}") for asked in (
        "Your application is incomplete: we still need two references. Please reply with their names and phone numbers.",
        "Please upload your nursing license.", "Your resume file could not be opened. Please send it again.", "Can you work weekends? Reply YES or NO.",
        "You're shortlisted.", "You've been shortlisted for this role.",
        # The same asked in other words.
        "Please reply by Friday if you still want to be considered.", "Please don't forget to sign the attached form.", "Kindly send us your certificate.",
        "Your resume didn't attach.", "We couldn't open your cover letter.", "Your application is missing your license number.",
        "We still need your transcript.", "We need to know your start date.", "We are waiting for your references.", "Action required: your work history.",
        "Reply YES to confirm you can work nights.", "Upload your license by Monday.", "To finish, send us a copy of your permit.",
        "You need to complete a skills check.", "You must submit a writing sample.", "We invite you to complete an online assessment.",
        "Are you legally authorized to work in the United States?", "What are your salary expectations?", "How soon could you start?",
        "Do you have a forklift license?", "We tried to call you this morning.", "Please call Dana on 608 555 0142.", "Please complete the survey to continue.",
        "This step is not optional: please complete the form.", "Please click the link below to complete your assessment.",
        "Please let us know if you can work weekends.", "Please answer the questions below.", "Have a question for you: can you drive?",
        "Please complete the assessment, and call me with any questions.", "Please complete https://tests.example/9f2 by Friday.",
        "Please complete the assessment and the optional survey.", "Please send us:\n- your license\n- two references",
        "Please confirm that you can start on Monday. If you have any questions, call 608 555 0142.",
        # Asked with no "please": sent to a page to finish a step, given so long for it, or told it isn't done.
        "Click here to complete your application: https://tests.example/9f2", "Click the link below to take the assessment. It closes on Friday.",
        "Click the link below and complete the assessment.", "Tap this link to upload your license.", "Log in to complete your application.",
        "To complete your application, click here.", "To upload your license, sign in to your profile.", "You have 3 days to complete the assessment.",
        "You have until Friday to complete the assessment.", "You have 48 hours to respond.", "You have not yet completed your application.",
        "You still haven't completed the assessment.", "Your application is not yet complete.",
        "If you have not completed the assessment, please do so by Friday.", "All applicants are required to complete the assessment within 5 days.",
        "You are required to complete a skills check.", "Applicants must complete the skills check.", "You must be available on Saturday.",
        "You must be 18 or older. Please upload your ID.",
        # Waiting for something of yours.
        "Your application is on hold until we get your transcript.", "We can't review your application until we receive your transcript.",
        "We cannot move forward without your signed release form.", "Please share your portfolio.", "Share your portfolio with us.",
        "Please share it with us by Friday.",
        # Wanting to talk with you, or to know something.
        "Our recruiter Dana will call you tomorrow at 10.", "Dana will ring you on Monday.", "I left you a voicemail.",
        "We tried calling you but got no answer.", "We tried reaching you this morning.", "Let me know if you can work weekends.",
        "Let us know whether you can start on Monday.", "Let me know if you need a visa.", "Let us know your experience with welding.",
        "Is your license current?", "Do your hours have to end at 3?", "Are you a licensed nurse?", "Are you a veteran? Reply YES or NO.",
    )),
)
# The other side of those: what receipts say to everyone, with nothing asked of you.
NOTHING_ASKED = tuple((YOURS, f"{RECEIVED} {said}") for said in (
    "We'll reach out within two weeks.", "We will review it and reach out within 10 business days.", "Questions? Call us at 608 555 0142.",
    "For questions about your application, please call 608 555 0142.", "If you have any questions, please contact us at 608 555 0142.",
    "Need help? Email us at help@larkspurfoods.com.", "If you need an accommodation, please call 608 555 0142.",
    "Please take a moment to complete our optional survey.", "We'd value your feedback: please complete this short survey.",
    "Please complete the voluntary self-identification form.", "Please tell us about your experience of applying.",
    "Please do not reply to this email.", "Please don't respond to this message, which isn't monitored.", "Please note that we don't take calls.",
    "Please allow two weeks for a reply.", "Please keep this email for your records.", "Please add careers@larkspurfoods.com to your contacts.",
    "Please check your spam folder for our messages.", "No further action is required.", "There's nothing more you need to do.", "You don't need to do anything else.",
    "Please let us know if you have any questions.", "If you did not apply, please let us know.", "If your details change, please update your application.",
    "If you are selected for an interview, you will need to complete a background check.", "If you are shortlisted, please bring your license.",
    "What happens next? We read each application.", "Did you know we have 12 plants?", "When will you hear from us? Within two weeks.",
    "You can check the status of your application at any time.", "Please log in to check your application.", "If you no longer wish to be considered, please reply to this email.",
    "Please submit a separate application for each role.", "Want to hear about other jobs? Join our talent community.", "Follow us to see what we do.",
    "If anything is missing, we'll let you know.", "Should you need to make changes, please log in to your profile.",
    "Reply STOP to opt out.", "If someone asks you to send money, please contact us at once.", "Here is what you need to know: we hire in stages.",
    "We need time to read every application, so please bear with us.", "Please wait to hear from us; there is no need to call.",
    "Please take a few minutes to complete the Work Opportunity Tax Credit survey.", "Would you like to receive job alerts? Sign up here.",
    "If you'd like to withdraw, please sign in and select Withdraw.", "Please contact us at 608 555 0142 only if your details change.", "Candidates we shortlist will be contacted.", "Whether or not you're shortlisted, we'll write to you.",
    # The same words as an asking's, said to everyone or left to you.
    "If we need anything else, we'll contact you.", "If we need more information, we'll call you.", "We'll let you know if we need anything from you.",
    "Click here to view your application status.", "Click here to update your profile.", "Click here to complete our short survey.",
    "To check your status, click here.", "To complete the voluntary form, click here.", "Log in to view your application.", "Log in to provide feedback.",
    "Visit our careers page to see other roles.", "Open roles: we're looking to fill many.", "Sign in to submit another application.",
    "You have 30 days to withdraw your application.", "If you have not submitted an application, please ignore this email.",
    "If you have not completed the voluntary survey, please do so by Friday.", "You are not required to complete the survey.",
    "Successful candidates are required to complete a background check.", "Selected applicants must complete a drug screen.",
    "If hired, you will be required to provide proof of identity.", "You must be 18 or older and legally authorized to work in the United States to be hired.",
    "If your application is on hold, we'll tell you.", "We won't review applications until we have closed the posting.",
    "A recruiter will call you within two weeks.", "If you're a fit, Dana will call you on Monday.", "We will call you Monday to Friday only.",
    "Let us know if you have any questions.", "Let us know if you need anything.", "Let us know what you think.", "Let us know how we did.",
    "Please share this job with a friend.", "Please share your feedback with us.", "Is your profile up to date? Sign in to check.",
    "Has your address changed? Sign in and update it.", "Are you a veteran? Learn about our veterans program.",
    "Let us know what you thought of the process.", "Is your resume working for you? Read our tips.", "Once you are hired, you are required to complete training.",
    "If you wish to submit more documents, sign in to upload them.", "How did we do? Click here to complete a two-question poll.",
    "Please note you must apply to each position separately.", "Visit our careers site to complete a profile.",
    "Please review our Privacy Notice and take note of your rights.", "If you need to update your resume, please log in to your profile and upload a new one.",
    "If you receive such a request, please contact us at security@larkspurfoods.com. Please verify that emails come from @larkspurfoods.com.",
))

# After an interview (#846): turned down in softer words, which no rule could list. Read as "" or as a rejection, never as a
# response, once an interview is logged.
AFTER_INTERVIEW = (
    (INTERVIEWED, "Thank you for interviewing with us. The team has decided to pass."),
    (INTERVIEWED, "Thanks for coming in on Tuesday. After talking it over, we're going to pass this time."),
    (INTERVIEWED, "It was great to meet you. We went with someone whose background was a closer match."),
    (INTERVIEWED, "Thank you for your time in the interviews. We've extended an offer to another finalist, who accepted."),
    (INTERVIEWED, "The panel enjoyed the interview, but felt the level wasn't quite right for this team."),
    (INTERVIEWED, "Hi Alex, I wanted to follow up after your onsite interview. We've chosen a different path for this hire."),
    (INTERVIEWED, "Thanks for the time you spent with the team. We won't be continuing the interview process."),
    (INTERVIEWED, "We loved meeting you. Sadly it's a no for this role, but let's keep in touch about future openings."),
    (INTERVIEWED, "I have an update on your interview. The team didn't reach a yes. I'd be happy to talk through the feedback."),
    (INTERVIEWED, "Thanks again for the phone screen. The hiring manager would like to see more hands-on management experience."),
    (INTERVIEWED, "Your interviews went well, and it was a close call. In the end the team chose to stop here."),
    (INTERVIEWED, "Thank you for the technical interview. We're not going to schedule the next round."),
    (INTERVIEWED, "We appreciated your availability for the interviews. The role is going to an internal candidate."),
    (INTERVIEWED, "Congratulations on reaching the final round. The team has decided to pass."),
)
# The other side of those: still a response then, since it asks for something or makes an offer.
STILL_RESPONSES = (
    (INTERVIEWED, "We'd love to have you meet the hiring manager next week. What times work?"),
    (INTERVIEWED, "Congratulations! We are pleased to offer you the position."),
    (INTERVIEWED, "Can we schedule a call on Friday to discuss next steps?"),
    (INTERVIEWED, "The feedback was great. Are you free on Monday for the final interview?"),
)

# What neither side may take: someone answering, in words that brush against both.
RESPONSES = (
    (YOURS, "Thanks for applying. Sam from our team will reach out today to schedule your phone screen."),
    (YOURS, "We've received your application and would like to talk about next steps."),
    (YOURS, "We've reviewed your application and would like to move forward with an interview."),
    (YOURS, "The other role has gone, but we'd love to interview you for this one. Are you free on Tuesday?"),
    ("Quick question", "Hi Alex, I saw you applied. Do you have 15 minutes this week?"),
    (YOURS, "We'd like to make you an offer of employment."),
    (YOURS, "We received your application and would love to meet you. Let me know if Tuesday works for an interview."),
    # A receipt's subject over someone who wants something (#845).
    ("Thank you for applying to Contoso", "Thank you for applying. We'd like to meet you on Thursday."),
    # How they interview everyone, beside an interview that's yours.
    (YOURS, "We've received your application. Pick a time for your interview. Here is how Contoso conducts interviews."),
    (YOURS, "We've received your application. This page says how we run your interviews on Thursday."),
    (YOURS, "We received your application. I'd like to walk you through how our team conducts interviews on Tuesday at 3."),
    (YOURS, "We received your application. See our guide to how Contoso conducts interviews before you come in tomorrow."),
    (YOURS, "We received your application. See our guide to how Contoso conducts interviews: we'll see you on 14 January."),
    (YOURS, "We received your application. Dana will guide you through how our team conducts interviews."),
    (YOURS, "We received your application. Here is how our team does interviews: pick a slot on this page."),
    (YOURS, "We are moving forward with your candidacy, and other candidates have already booked. Pick a time for your interview."),
)
# A real answer beside a word that rejections use: shown, and never called a rejection.
NOT_REJECTIONS = (
    ("Your interview", "Unfortunately Sam is out on Tuesday. Could we move your interview to Wednesday?"),
    ("Your interview", "The 2pm slot is no longer available. Can we schedule the call for 3pm instead?"),
    (YOURS, "We can't move forward with your application until you complete the coding test."),
    (YOURS, "Sam can't take calls on Monday, but is looking forward to your interview on Tuesday."),
    (YOURS, "I'm sorry for the delay. We'd like to set up a call this week."),
    # An invitation or an offer in the same words as a rejection, said of something else.
    (YOURS, "Hi Alex, we haven't filled this role yet and we'd love to interview you. Does Tuesday work?"),
    (YOURS, "We have not selected a date yet. Which days suit you for the interview?"),
    (YOURS, "We never move forward without a phone screen. Are you available for a chat on Monday?"),
    (YOURS, "We have chosen not to run a coding test. Instead you'll interview with two engineers."),
    (YOURS, "We'd rather not go ahead with a video call. Could we schedule you onsite?"),
    (YOURS, "The last person we hired was not a good fit for the team. Your interview is on Monday at 10."),
    (YOURS, "You were not selected for the Analyst job, but we would like to interview you for Process Engineer."),
    (YOURS, "Congratulations! You were chosen over other candidates who had more experience."),
    (YOURS, "We decided to not wait for the panel, and we'd love to interview you on Monday. Are you free?"),
    (YOURS, "We're moving forward with other candidates in parallel, and we'd like to invite you to the final interview."),
    # A step on the way that waits for you, or that went wrong.
    (YOURS, "We can't move forward without your signed release form. Please sign it today."),
    (YOURS, "Unfortunately, we can't move forward without your signed release form."),
    (YOURS, "We received your application. We can't proceed with your application without your signed form."),
    (YOURS, "Unfortunately, the link we sent has expired. Here is a new link to the assessment."),
    (YOURS, "Unfortunately, we couldn't open your resume. Please send it again."),
)
# A talk that has to move, or that they can't make, said with regret and none of a response's words: shown, with no
# label, since the call may still be on.
MOVED_TALKS = (
    ("Our call", "Hi Alex, Unfortunately I have to move our call from Tuesday 2pm to Wednesday 2pm. Hope that still works!"),
    ("Tuesday", "Unfortunately something came up, so we'll need to push our chat back a day."),
    ("Tuesday", "Unfortunately I need to reschedule. Is Thursday at 10 any good?"),
    ("Tuesday", "Sorry to say we have to postpone tomorrow's call with Sam."),
    ("Our call", "Unfortunately I can't make our call on Friday. Monday at the same time?"),
    ("Our call", "Unfortunately I won't be able to join the call today."),
    ("Our call", "Unfortunately Sam has to cancel our meeting on Tuesday. We'll send a new time."),
    ("Our call", "Unfortunately our call on Tuesday has to be moved to Wednesday."),
    ("Our call", "Unfortunately, the time we picked no longer works, so your slot has been changed to 3pm."),
    ("Rescheduled: call with Contoso", "Unfortunately Tuesday no longer works."),
)
# The other side: bad news in words that brush against a move, which is still a rejection.
NOT_MOVED_TALKS = (
    (YOURS, "Unfortunately, we have decided to move in another direction."),
    (YOURS, "Unfortunately, we can't move your application on to the call stage."),
    (YOURS, "Unfortunately, the role has changed since our call, and we won't be hiring for it."),
    (YOURS, "Unfortunately, it's a no this time. Thank you for making time for our call."),
    (YOURS, "Unfortunately, we have to cancel our call, as the position has been filled."),
    (YOURS, "Unfortunately, we can't make you an offer. Thank you for the call."),
    (YOURS, "Unfortunately, our team had to make a hard call, and it's a no."),
    (YOURS, "Unfortunately, after our call we've moved on."),
    (YOURS, "Unfortunately, our plans were moved to next year and this search has ended."),
    (YOURS, "After careful consideration we have decided to not fill this opening."),
    (YOURS, "Thank you for applying. We will not be filling this role."),
)
# The other side of those: turned down, in mail that also invites you to something, or speaks of the interview you had.
STILL_REJECTIONS = (
    (YOURS, "We've decided not to move forward. We'd be happy to offer feedback on your interview."),
    (YOURS, "We won't be moving forward with your application. We'd love to stay in touch, and invite you to join our talent community."),
    (YOURS, "You were not selected. We'd like to thank you for your availability and for the time you spent talking with us."),
    (YOURS, "The position has been filled. If another role opens, we'd love to talk with you."),
    (YOURS, "Following your interview on Monday, we've decided to go with another candidate. We want to wish you well."),
    (YOURS, "Your application was not successful. We're pleased to invite you to our open day in May."),
    # An offer, and not to you.
    (YOURS, "We've made an offer of employment to another candidate."),
    (YOURS, "We received your application. We have extended an offer to another candidate."),
    # In the words of a step that waits, or went wrong, and it's the job itself that's gone.
    (YOURS, "We can't move forward without a security clearance."),
    (YOURS, "We won't be moving forward with your application, and couldn't have filled this role without your patience."),
    (YOURS, "Unfortunately, we can't open the position this year."),
    (YOURS, "Unfortunately, the position has expired."),
    (YOURS, "Unfortunately, the link we sent has expired. Unfortunately, we've also gone another way."),
)

# Someone asking for a talk, in the ways a call is set up: how long, what sort, and what it's called (t3-realdata).
SETTING_UP = (
    (YOURS, "Could we set up a 30-minute call this week to talk about the role?"),
    (YOURS, "Could we set up a 30 minute call this week?"),
    (YOURS, "I'd like to set up a short call with the hiring manager."),
    (YOURS, "Let's set up a quick chat on Thursday."),
    (YOURS, "We want to set up an initial conversation with you."),
    (YOURS, "I'm setting up a first call for next week. Tuesday or Wednesday?"),
    (YOURS, "Can we arrange a call for Friday?"),
    (YOURS, "I'd be glad to arrange a brief Zoom call."),
    (YOURS, "Shall we organise a short meeting with the team?"),
    (YOURS, "Please book a 20-minute slot with me."),
    (YOURS, "Would you hop on a quick call tomorrow?"),
    (YOURS, "Could you jump on a call with Sam and me?"),
    (YOURS, "Can we find 15 minutes on Monday?"),
    (YOURS, "I'd love to grab thirty minutes with you this week."),
    (YOURS, "Can we have a quick call about the role?"),
    (YOURS, "Would you like to have a brief conversation with our director?"),
)
# What shares those words and asks for no talk, which stays as it was: something else set up, or a meeting of theirs.
NOT_SETTING_UP = (
    (YOURS, "We received your application. Please set up a candidate profile to follow it.", RECEIPT),
    (YOURS, "We received your application. You can set up a new job alert at any time.", RECEIPT),
    (YOURS, "We received your application. Set up your account to track it.", RECEIPT),
    (YOURS, "We received your application. The team has a weekly meeting to review applications.", RECEIPT),
    (YOURS, "We received your application. We set up a short weekly meeting to review applications.", RECEIPT),
    (YOURS, "We received your application. If it's a match, we will set up a 30-minute call.", RECEIPT),
    (YOURS, "We received your application. Please find 10 minutes to complete our survey.", RECEIPT),
    (YOURS, "We received your application to set up a new call center in Dayton.", RECEIPT),
    (YOURS, "We received your application. We've set up a new call for papers too.", RECEIPT),
    (YOURS, "We won't be moving forward. I'd be happy to set up a short call to give feedback, as you asked.", ""),
    (YOURS, "Thank you for applying. We've decided to go with another candidate, who can set up a new test lab in a short time.", REJECTION),
)

COLLEAGUE = "Wen Okonkwo-Hale <wen@contoso.com>"
CANDIDATE = "Jordan Ellis <jordan.ellis@example.com>"
LETTER = ("Dear Hiring Manager,\n\nI'd love to talk about the role, and I'm available for an interview next week. "
          "Unfortunately I missed your open day.\n\nJordan")
ASKED = "Happy to meet Jordan. Can you arrange an interview with the bench team next week?"


def _gmail(who, text):
    return f"---------- Forwarded message ---------\nFrom: {who}\nDate: Mon, Nov 9, 2026 at 9:00 AM\nSubject: Staff Engineer\nTo: Sam Lee <sam@contoso.com>\n\n{text}"


def _apple(who, text):
    return f"Begin forwarded message:\n\nFrom: {who}\nSubject: Staff Engineer\nDate: November 9, 2026 at 9:00:00 AM EST\nTo: Sam Lee <sam@contoso.com>\n\n{text}"


def _outlook(who, text):
    return f"________________________________\nFrom: {who}\nSent: Monday, November 9, 2026 9:00 AM\nTo: Sam Lee <sam@contoso.com>\nSubject: Staff Engineer\n\n{text}"


ABOVE = "See below, and sorry for the wait."
# Mail from sam@contoso.com that forwards another, as (subject, text, its kind, words the page shows, words it doesn't).
# What a colleague wrote is the news. What anyone else did, such as the candidate's own letter, isn't an answer.
FORWARDS = (
    ("Fwd: Staff Engineer", f"{ABOVE}\n\n{_gmail(COLLEAGUE, ASKED)}", RESPONSE, "Happy to meet Jordan", "From:"),
    ("Fwd: Staff Engineer", _gmail(COLLEAGUE, ASKED), RESPONSE, "Happy to meet Jordan", "Nov 9"),
    ("Fwd: Staff Engineer", f"{ABOVE}\n\n{_apple(COLLEAGUE, ASKED)}", RESPONSE, "Happy to meet Jordan", "wen@"),
    ("FW: Staff Engineer", f"{ABOVE}\n\n{_outlook(COLLEAGUE, ASKED)}", RESPONSE, "Happy to meet Jordan", "Sent:"),
    ("Fwd: Staff Engineer", f"{ABOVE}\n\n{_gmail(COLLEAGUE, 'We have decided to go with another candidate for this one.')}", REJECTION, "another candidate", "From:"),
    ("Fwd: Staff Engineer", f"{ABOVE}\n\n{_gmail('Wen <wen@eu.contoso.com>', ASKED)}", RESPONSE, "Happy to meet Jordan", "From:"),
    # The letter under a colleague's answer stays out, whichever way it was quoted.
    ("Fwd: Staff Engineer", f"{ABOVE}\n\n{_gmail(COLLEAGUE, f'Let me check the budget.{chr(10)}{chr(10)}On Mon, Jordan Ellis <jordan.ellis@example.com> wrote:{chr(10)}{LETTER}')}",
     "", "check the budget", "open day"),
    ("Fwd: Staff Engineer", f"{ABOVE}\n\n{_gmail(COLLEAGUE, f'What do you think?{chr(10)}{chr(10)}{_gmail(CANDIDATE, LETTER)}')}", "", "What do you think?", "open day"),
    # The candidate's own letter, sent on or sent back.
    ("Fwd: Staff Engineer", f"{ABOVE}\n\n{_gmail(CANDIDATE, LETTER)}", "", ABOVE, "open day"),
    ("Fwd: Staff Engineer", f"{ABOVE}\n\n{_apple(CANDIDATE, LETTER)}", "", ABOVE, "open day"),
    ("FW: Staff Engineer", f"{ABOVE}\n\n{_outlook(CANDIDATE, LETTER)}", "", ABOVE, "open day"),
    ("Fwd: Staff Engineer", f"{ABOVE}\n\n{_gmail('Jordan Ellis', LETTER)}", "", ABOVE, "open day"),
    ("Fwd: Staff Engineer", f"{ABOVE}\n\n{_gmail('wen@contoso.com <jordan.ellis@example.com>', LETTER)}", "", ABOVE, "open day"),
    # A reply's history is what was said before, whoever said it.
    ("Re: Staff Engineer", f"The role has gone quiet, and I'll write in May.\n\n{_outlook(COLLEAGUE, ASKED)}", "", "gone quiet", "Happy to meet"),
    ("Re: Staff Engineer", f"The role has gone quiet.\n\nOn Mon, {COLLEAGUE} wrote:\n> {ASKED}\n>\n> {_gmail(COLLEAGUE, ASKED)}", "", "gone quiet", "Happy to meet"),
    ("Re: Staff Engineer", f"The role has gone quiet.\n-----Original Message-----\nFrom: {COLLEAGUE}\n{ASKED}", "", "gone quiet", "Happy to meet"),
)

# What a mail's plain part says when the message itself is only in its HTML: nothing, or how to see it.
SEE_THE_HTML = (
    "", "\n", " \t\n\n", "\u00a0\n", "\u200b\u200c \ufeff\n",
    "This message is best viewed in HTML", "This message is best viewed in HTML.\n", "This email is best viewed as HTML in a modern email program.",
    "To view the message, please use an HTML compatible email viewer!", "To view this email, please use an HTML-capable email client.",
    "This email requires an HTML-capable mail reader.", "This is an HTML email.", "This is an HTML message. Please enable HTML to read it.",
    "HTML version only", "[HTML only]", "Please view this email in HTML.", "Please open this message in HTML format.",
    "Your email client does not support HTML messages.", "Your email client can't display HTML. View this email in your browser: https://mail.contoso.com/v/1",
    "Your mail program cannot display this message.\nPlease view it in your browser:\nhttps://mail.contoso.com/v/1",
    "View this email in your browser <https://mail.contoso.com/v/1>", "View in browser", "View online: https://mail.contoso.com/v/1",
    "If you can't see this email, view it in your browser.", "If you are having trouble viewing this email, click here: https://mail.contoso.com/v/1",
    "Having trouble viewing this email? Open it in your browser.", "Trouble reading this message? View the web version",
    "To view this email as a web page, go to the link below:\nhttps://mail.contoso.com/v/1", "View this email as a web page",
    "Sorry, your email client does not support HTML.",
    "HTML content follows", "Your e-mail reader doesn\u2019t support HTML. Please switch to an HTML view.",
    "------\nThis message is best viewed in HTML\n------",
)
# And ones that say something, however little, which is what's read.
SAYS_SOMETHING = (
    "Hi Jordan,\n\nWe would like to interview you.\n\nView this email in your browser: https://mail.contoso.com/v/1",
    "View this email in your browser\n\nThank you for applying.", "Your offer is ready. View it online: https://jobs.contoso.com/offer/1",
    "Unfortunately we won't be moving forward.", "Please call me.", "OK", "See attached.", "Your HTML test is attached.", "Please send your HTML portfolio.",
    "You have an interview on Tuesday. If you can't see this email, view it in your browser.", "We need someone who knows HTML.",
    "Please complete the HTML exercise in your browser.", "You have a new message from Contoso. View this email in your browser.",
    "To view your offer, sign in here: https://jobs.contoso.com", "https://jobs.contoso.com/interview/1", "Interview: https://jobs.contoso.com/interview/1",
    "To pick a time, go to our web page: https://jobs.contoso.com", "Sorry, the page is closed.",
    "We can't view your application in our browser. Please send it again.", "If you're having trouble viewing the assessment, reply to this email.",
    "> This message is best viewed in HTML", "-- \nSam Ortiz\nContoso", "Your interview is online: https://meet.contoso.com/1",
)

# From an address nobody reads, a receipt in whatever words: it says the application came in, asks nothing and gives no day to come.
A_MACHINES_RECEIPTS = (
    ("Application Received", "Hi Jordan,\n\nThis is to let you know your application for Shift Welder reached us. Our recruiting team looks at every one, "
     "and it can take up to three weeks.\n\nContoso Talent"),
    ("We got your application!", "Hey Jordan! Your application for Shift Welder just landed. Sit tight, a real human will read it.\nThe Contoso crew"),
    ("Thanks for your interest in Contoso", "Thank you for your interest in a career at Contoso. We have your resume on file for Shift Welder. If there is a "
     "fit we will be in touch."),
    ("Your application to Contoso", "Jordan, your materials are with our hiring team. No further action is needed right now. You can log in to your account "
     "any time to see where things stand."),
    ("Contoso - Shift Welder", "Thanks for applying! What happens next? Our team reads each application within 10 business days. If it's a match, a "
     "recruiter will call to set up an interview."),
    ("Confirmation: Shift Welder (R-10442)", "You have successfully applied to Shift Welder at Contoso. Application ID: 88213344. Date submitted: 01/04/2027."),
    ("Application submitted", "Congratulations! Your application has been submitted. Track your status in the candidate portal."),
    ("Thank you", "Thank you for taking the time to apply to Contoso. We're excited you want to join us. Due to the number of applicants we can only contact "
     "those selected for an interview."),
    ("Your job application", "We appreciate your interest in joining our team. This message confirms that we have your application for the position of Shift "
     "Welder. Please do not reply to this email as this mailbox is not monitored."),
    ("Shift Welder at Contoso", "Dear Jordan Ellis, We've added your application to our system. You'll hear from us either way. In the meantime, follow us "
     "on LinkedIn to see life at Contoso."),
    ("Application confirmation", "Hello Jordan, Thank you for submitting your resume. It has been forwarded to the hiring manager for review. Should your "
     "qualifications meet our needs, we will contact you to arrange an interview. Regards, Human Resources"),
    ("Thanks for applying, Jordan", "We know applying takes effort, so thank you. Your application is now in the queue. Our process usually has three steps: "
     "a phone screen, an onsite visit and an offer. We'll email you when there's news."),
    ("Contoso Careers: we have your information", "Thank you for creating a profile and applying. Your information will stay on file for one year. You can "
     "update your profile at any time."),
    ("You applied for Shift Welder", "Here's a copy of what you sent: resume.pdf. You applied on January 4, 2027 at 3:15 PM. Reference 55-201."),
    ("Application received - Shift Welder", "Your application has been received and is in review. You may be invited to complete an assessment or interview "
     "if your background fits. Watch your inbox, including spam."),
    ("Greetings from Contoso", "Your application arrived safely. Every applicant is considered for all locations. Contoso is an equal opportunity employer. "
     "Beware of scams: we never ask for money or interview over text."),
    ("Hello from the Contoso team", "Thanks for throwing your hat in the ring for the Shift Welder role! We'll take a look and get back to you soon."),
    ("Your submission", "We are in receipt of your application for employment. Applications are kept active for 90 days."),
    ("Application status: Received", "Status of your application for Shift Welder: Received. You'll get an email if your status changes."),
    ("Job application acknowledgement", "This is an automated acknowledgement of your application. A member of our staff will be reviewing it over the "
     "coming days. If you need an accommodation during the process, call 608-555-0142."),
    ("Thank you for your application", "Vielen Dank! Thank you for your application. We'll review it as soon as possible, usually by the end of the month."),
    ("Shift Welder", "We've received your application and we're reviewing it now. Interviews will begin after the posting closes. Only finalists will be "
     "contacted."),
    ("Application for Shift Welder", "Dear applicant, your application was received by the City. Applications are screened by Human Resources and then sent "
     "to the department. The process may take 4 to 6 weeks."),
    ("Thank you for applying", "Thank you for your application to Contoso. As a next step, our recruiters will review your experience against the job. You "
     "don't need to do anything else."),
    ("Application Received - Contoso", "Jordan,\nYour application has made it to us. Hang tight while we look it over.\n- The Contoso Recruiting Team"),
    ("Thank You for Applying at Contoso", "Thank you for applying at Contoso! We are looking forward to reading about you. Please allow two weeks for a "
     "reply."),
    ("We've got it!", "Your resume is in good hands. We read every resume that comes in and will reach out if we'd like to learn more."),
    ("Contoso | Application Confirmation", "Application confirmation number 4481923. Job: Shift Welder. Location: Fernhill, WI. Date received: Jan 4, 2027, "
     "7:58 PM CST."),
    ("Thanks for your application", "Thanks for your application! Our office hours are Monday through Friday, 8 am to 5 pm. We aim to reply to all "
     "applicants."),
    ("Your Contoso application", "Thank you for considering Contoso as your next employer. We have logged your application under Shift Welder. We review "
     "applications on a rolling basis."),
    ("Application successfully sent", "Your application was sent to Contoso. The employer will contact you directly if they are interested."),
    ("Online application", "Your on-line application has been transmitted. Print this page for your records. Applications remain active for six months."),
    ("Thank you from Contoso HR", "We are writing to confirm receipt of your employment application. All qualified applicants will receive consideration "
     "without regard to race, color, religion or sex."),
    ("Application for Shift Welder received", "Dear candidate, we appreciate the time you spent applying. If your qualifications match, you will be asked to "
     "complete an online interview. If not, we will keep your resume on file."),
    ("Contoso: application received", "Hi Jordan, great news, we got it! Our recruiters are reviewing applications this week and next. Cheers, the talent "
     "team"),
    ("Your application has been submitted", "Hello, you've applied to the following position: Shift Welder. To view or withdraw your application, sign in to "
     "your candidate account."),
    ("Application Acknowledgment", "Your application for the above position has been received by the Human Resources Department. The hiring process may take "
     "several weeks. You will be notified by email of any change in status."),
    ("Welcome to the Contoso candidate portal", "You now have an account and your application is on file. Use your email address to sign in."),
    ("RE: Shift Welder #4471", "This email confirms your application to Shift Welder #4471. Do not respond to this email; replies go to an unmonitored inbox."),
    ("Your application is being processed", "Your application is being processed. Expect to hear from us in 5-7 business days."),
    ("Contoso Careers", "Good day! We are pleased to inform you that your application has been received. Best of luck!"),
    ("Thank you for applying!", "Thank you for applying to Shift Welder. You might also like: Pipe Welder, Line Lead, Fitter. See all jobs."),
    ("Application Received", "Thank you. Your application for the position of Shift Welder has been received. We appreciate your interest in employment with "
     "Contoso."),
    ("We got your application!", "Hi Jordan, We got your application! Our team is small, so it might take a little while to get through them all. Talk soon, "
     "Contoso"),
    ("Contoso: Thanks for applying", "Hi Jordan, Your next adventure might start here. We will review your profile and contact you if there is a match. "
     "Learn about life at Contoso."),
    ("Your application was received", "This message is to confirm your application for requisition 44120 was received on January 4, 2027. You can check its "
     "status by logging in."),
    ("Contoso job application", "Thank you for filling out our application. We hire year round, and we keep applications for one year."),
    ("Thank you for applying to Contoso!", "We're thrilled that you applied to Contoso! We've been making pumps since 1952 and people are the heart of what "
     "we do. Our recruiters will review your application soon."),
    ("Employment application", "Dear Applicant: Your employment application has been successfully submitted to Contoso School District. Applicants who meet "
     "the requirements will be contacted by the hiring principal."),
    ("Thanks!", "Thanks for applying, Jordan! Your resume is now in our system and visible to our hiring managers. No need to apply twice."),
    ("Received: Shift Welder", "Hi there, just a quick note to say your application is in. We're a family company and read each one ourselves. Have a great "
     "day!"),
    ("Your application for Shift Welder", "We know waiting is hard. Your application is in our hands and you'll hear from us within 14 days whatever we "
     "decide."),
    ("Application Receipt", "Receipt for application 99812. Please keep this number. Questions? Email jobs@contoso.com."),
    ("Your Application Has Been Submitted", "Thank you for submitting your application to the County of Fernhill. An eligible list will be set up once all "
     "applications are scored."),
    ("Hi Jordan", "We've received your application to join the team at Contoso and are excited to learn more about you. Our talent team will be in touch "
     "about next steps."),
    ("Application Received", "Hello Jordan Ellis, Contoso has received your application for the Shift Welder position. Our staff is going through "
     "applications now. If you are a good match we will contact you."),
    ("Your application at Contoso", "We have your application and will get to it shortly. This inbox isn't checked, so please don't write back."),
    ("Thanks for applying, Jordan!", "Boom! Your application is on its way to our hiring team. Until then, check out our blog."),
    ("Thank you for your interest in Contoso", "Thank you for applying for employment with Contoso. Your application will be kept in our active files for "
     "six months. Contoso is a drug-free workplace."),
    ("Jordan, we have your application", "Every person who applies gets an answer from us. Yours will come by email once the team has gone through all of "
     "them."),
    ("Application #7718", "Application #7718 was received by Contoso HR. To see your application, go to your account."),
    ("Resume received", "We've got your resume. Our recruiters will compare it with our open jobs and reach out if something fits."),
    ("Thanks for applying to Contoso", "Thanks for your application! Did you know Contoso was named one of the best places to work? Learn more on our "
     "website."),
    ("Application complete", "You have completed your application to Contoso. A summary is attached for your records."),
    ("Your Shift Welder application", "Thank you for your time and effort in completing the application. All applications are given careful consideration."),
    ("Application Received", "Dear Jordan, this email verifies that your application for Shift Welder was received by the Contoso HR office. Someone will "
     "review it in the order it came in."),
    ("Thanks for your application, Jordan", "Thanks for your interest in working here! Your application was delivered to the hiring team. Good luck!"),
    ("Shift Welder application receipt", "Your application was entered into our applicant tracking system on 01/04/2027. Thank you, Contoso Human Resources."),
    ("Thank you for applying", "We appreciate you taking the time to apply. Applications are reviewed weekly by the plant. If selected, you'll be asked in "
     "for an interview."),
    ("Your application", "Hi! This is an automatic message to tell you that your application has arrived. A copy is stored in your profile."),
    ("Application submitted: Shift Welder", "Nice work, Jordan. You've submitted your application to Contoso. Employers usually respond within two weeks."),
    ("We have received your resume", "Thank you for contacting Contoso about work. Your resume has been received and will be compared with current openings."),
    ("Application Confirmation", "Your job application was successfully received. Please do not send a second application for the same job."),
    ("Thanks from the Contoso team", "Thank you for your application! We look forward to getting to know you through it. Our recruiters are on it."),
    ("Application Received!", "Hi Jordan, thanks for sending us your application for Shift Welder. We have a lot of people to get through, so bear with us. "
     "Contoso People Team"),
    ("Your application to Contoso", "We are happy to confirm that we have your application. The hiring manager looks at new ones twice a week."),
    ("Contoso Careers - Application Received", "Dear Jordan, Your application for Shift Welder (Req 2210) was received. You will receive an email if you are "
     "chosen for an interview. This mailbox does not accept replies."),
    ("We received your application", "Hello! We received your application for Shift Welder. We will be in touch if we want to go further. Follow our page "
     "for more openings."),
    ("Thank you for applying to Contoso", "Thank you for your application. Because of the number we get, we can't answer each person. If you have not heard "
     "from us in 30 days, please consider the job filled."),
    ("Application acknowledgement", "Thank you for applying for the post of Shift Welder. Your application has been passed to the hiring panel. Reference: "
     "2210-7."),
    ("Your application is in!", "Thanks Jordan. Your application is in. While you wait, read about our benefits and our people."),
    ("Application submitted", "Your application for Shift Welder has been submitted to Contoso through our job site. You can view all your applications in "
     "My Jobs."),
    ("Contoso: receipt of application", "This is an automated reply to let you know we got your resume. We will keep it for future openings as well."),
    ("Thanks for applying", "We appreciate your interest in Contoso and the time you've invested in applying. Our team will review your application and get "
     "back to you if there's a fit."),
    ("Thank you", "Your application was sent. You applied for Shift Welder at Contoso. Good luck with your job search!"),
    ("Application received", "Your application for employment was received at 7:58 PM on Monday, January 4, 2027. Contoso does not discriminate on the basis "
     "of age."),
    ("Your resume has been received", "Hello Jordan, this is to confirm that we have your resume and cover letter for Shift Welder. Our HR staff will go "
     "over them in the coming weeks."),
    ("Application received - thank you", "We got your application. Since 1952 Contoso has made pumps for farms. We think you will like it here."),
    ("Contoso application #55120", "Your application #55120 for Shift Welder is now under review. Most people hear back within three weeks. We appreciate "
     "your patience."),
    ("Thanks for applying!", "You did it! Your application has been sent to the Contoso team. Need to change something? Log in to your profile."),
    ("Application Confirmation", "Thank you, Jordan. We acknowledge receipt of your application. Only shortlisted candidates will be contacted for the next "
     "stage."),
    ("Application received", "Dear Jordan, we have received your application. Because hiring is done by each store, a store manager will contact you if "
     "there is an opening. Stores are open daily from 9 am to 9 pm."),
    ("We have your application", "Thanks for taking an interest in us. Your application will be looked at by a real person. No robots, we promise."),
    ("Your application to Contoso was submitted", "Hi Jordan, your application to Contoso was submitted on Jan 4, 2027. The company was notified. Keep "
     "applying: people who apply to more jobs get hired sooner."),
    ("Thank you", "Thank you for your application for Shift Welder. We wish you luck and will be in contact should you be successful."),
    ("Application complete", "Thank you for completing your application with Contoso. All hires must pass a drug test and a background check."),
    ("Contoso received your application", "Hello, and thank you for your application to be a Shift Welder. We're a busy shop, so replies can take a while."),
    ("Application receipt", "Your application has been safely received by our system. You'll get another email from us after a recruiter reads it."),
    ("Shift Welder: application received", "We've got your application for Shift Welder, second shift. Please save this message. Contoso HR, 200 Oak Street."),
    ("You applied to Contoso", "Jordan, you applied to Contoso today. Here's what we have: name, phone, resume. If anything is wrong, edit it in your "
     "account."),
    ("Application submitted!", "Your application was submitted to Contoso. Hiring teams typically take one to two weeks. Browse more jobs like this one."),
    ("Welcome, and thanks for applying", "Thank you for wanting to work with us. Your application is in our database, and our recruiter for the plant will "
     "read it."),
    ("Application Confirmation Notice", "This notice confirms that the City of Springfield has received your application for Shift Welder. Do not call to "
     "ask about its status."),
    ("Thank you for your application", "Your details have reached our recruitment team safely. We'll only be in contact if we need more from you."),
)
# From the same address, a no, a yes, a step to take, a day or a question, however like a receipt the rest of it is.
A_MACHINES_ANSWERS = (
    ("Your application to Contoso", "Thank you for applying. Before we can review your application, please complete this 10 minute assessment."),
    ("Next steps for your application", "Thanks for applying to Contoso. We'd like you to take a short quiz. Click here to begin."),
    ("Shift Welder", "We received your application. Pick a time to talk with us: calendly link."),
    ("Application received", "Thanks for applying! Are you able to work nights?"),
    ("Application received", "Thank you for applying. You're invited to an open interview on Thursday at our plant."),
    ("Update on your application", "Thank you for applying to Contoso. After careful review, we have decided to pursue other candidates."),
    ("Thank you for applying", "We received your application. At this time we will not be moving forward."),
    ("Your application", "Your application was received but is missing a resume. Upload one to finish."),
    ("Action needed: your application", "We received your application. Sign the consent form so we can start your background check."),
    ("Contoso application", "Thanks for applying. The position has been filled."),
    ("Your application at Contoso", "We got your application. Join us Tuesday at 10 am, 200 Oak Street."),
    ("Application received", "Thanks for applying. Text START to 55512 to answer three screening questions."),
    ("Thanks for applying", "Your application came in and we want to meet you! Our recruiter will ring you tomorrow."),
    ("Application received", "Thank you for applying. Your video interview link is below and expires in 72 hours."),
    ("Your application", "Thank you for applying. Reply YES if you can start next week."),
    ("Application received", "We received your application. Do you have a valid driver's license?"),
    ("Shift Welder application", "Thanks for your application. Unfortunately this role is on hold."),
    ("Contoso: your application", "Thank you for applying. We think you'd be a great fit and want to schedule a call."),
    ("Your application is in", "Your application is in. One more thing: tell us which shift you prefer."),
    ("Your application", "Thanks for applying. You have been selected for the next step."),
    ("Thank you for your application", "We've received your application. Your skills test is waiting for you in the portal."),
    ("Application update", "Thank you for applying. Your application is no longer under consideration."),
    ("Application received", "We received your application. Please bring two forms of ID to orientation on January 11."),
    ("Your application with Contoso", "Thanks for applying. We'd like to offer you the Shift Welder job."),
    ("Thanks for applying", "We received your application. Can you send us two references?"),
    ("Application received", "Thank you for applying. The pay is $19 an hour. Does that work for you?"),
    ("You're almost done", "We received part of your application. Finish it by Friday."),
    ("Thank you for applying", "Thank you for applying. We're holding a hiring event Saturday from 9 to 1 and hope to see you."),
    ("Shift Welder", "Application received. Hiring manager Dana wants to know your desired pay."),
    ("Your application", "We have your application. The job closes on January 9 and we still need your transcript."),
    ("Your application", "Thank you for applying. While your background is impressive, we've chosen to go with someone else."),
    ("Your application", "Your application was received. It did not meet the minimum qualifications."),
    ("Application received", "We received your application. The hiring manager liked it. When could you come by the shop?"),
    ("Your application", "Thank you for applying. Our plant manager Dana will phone you Wednesday."),
    ("Your application", "Thank you for your application. We went with an internal candidate."),
    ("Regarding your application", "Thank you for applying at Contoso. We've decided on another applicant for the job."),
    ("Your application", "Thank you for applying. We are not hiring at this time."),
    ("Your application", "We have reviewed your application and won't be continuing with it."),
    ("Thanks for applying", "Thanks for applying. First, take our welding knowledge check: 12 questions, 8 minutes."),
    ("Your application", "We have your application. To move forward, record short answers on video at this link."),
    ("Your application", "Your application has been received. Log in to finish the last two sections."),
    ("Contoso application", "Thanks for applying! Grab a slot on our calendar: this link."),
    ("Your application", "We got your application and would like you to come see the shop floor."),
    ("Application received", "Thanks for applying. We'd like a copy of your welding certificate."),
    ("Application received", "Thanks for applying. Your phone number did not work when we called. What's a better one?"),
    ("Your application", "Application received. You're hired! Report to the front desk at 7 am."),
    ("Your application", "Thank you for applying. We can start you at $24. Interested?"),
    ("Your application", "Your application came in. The Shift Welder job is now part time. Still interested?"),
    ("Application for Shift Welder", "Thank you for applying. This position requires a certification that we could not find on your resume."),
    ("Application received", "We received your application. An employment verification form is attached for you to fill in."),
    ("Your application", "Thanks for applying. The job you applied to has been taken down."),
    ("Your application", "Thank you for applying. We're moving you to the interview stage."),
    ("Your application", "Thanks for applying. A recruiter, Sam, left you a voicemail."),
    ("Your application", "We got your application. Can start Monday? Call Dana, 608 555 0142."),
    ("Your application", "Your application has been received. Your references have been contacted."),
    ("Your application", "Thanks for applying. You did not pass the pre-screening questions."),
    ("Your application", "Your application has been received. We will hold interviews on January 12 at the Fernhill plant."),
    ("Application received", "Your application has been received. Your interview is set for the 12th at 2."),
    ("Your application", "Thanks for applying to Contoso. We chose to proceed with a candidate who has more experience."),
    ("Your application", "Thank you for applying. Thank you also for your patience. The role went to a current employee."),
    ("Your application", "We received your application. We tried calling. Ring back when you can."),
    ("Your application", "Thank you for applying. Our records show you applied before and were told no. That still stands."),
    ("Your application", "Thanks for applying. Use code 4471 to open your typing exercise."),
    ("Your application", "Thank you for applying. Our team reviewed your resume and has a couple of questions."),
    ("Your application", "Your application has been received. We ask all applicants to record a short video. The link works for three days."),
    ("Your application", "Thank you for applying. Shifts are 12 hours, with weekends. If that works, say so and we'll set you up."),
    ("Your application", "We received your application. The next step is a call with Dana. Her calendar is linked below."),
    ("Your application", "Thank you for applying. We're sending you a uniform. What size are you?"),
    ("Your application", "Thank you for applying to Contoso. Your application did not pass our review."),
    ("Your application", "We have your application. We've also got a night job you may like better. Shall we put you in for it?"),
    ("Your application", "Your application has been received. HR has flagged your work authorization answer. Contact Dana."),
    ("Your application", "Thank you for applying. You're on our short list."),
    ("Your application", "Thank you for applying. We will be closing this job without hiring."),
    ("Your application", "Thank you for applying. Our hiring team will review your application once you send in your certificate."),
    ("Your application", "Thanks for applying. The starting wage is $17, not $19 as listed."),
    ("Your application", "We received your application. Our shop is loud and hot. Come see it first and decide."),
    ("Your application", "Thank you for applying. The team would like a short work sample."),
    ("Your application", "Your application was received. We found two accounts under your name. Which should we keep?"),
    ("Your application", "Thanks for applying. You are no longer in the running."),
    ("Your application", "Thanks for applying. We'd rather hire somebody with a certificate."),
    ("Your application", "Your application has been received. Dana from HR is trying to reach you."),
    ("Your application", "Your application has been received. Enclosed is your exam ticket."),
    ("Your application", "Thank you for applying. Your seat at our welding trial is booked."),
    ("Your application", "Thank you for applying. We have forwarded your resume to our Fernhill plant, which has a job for you."),
    ("Your application", "Thank you for applying. Your interview time is in the portal."),
    ("Your application", "Your application was received. Your score was 62. The passing score is 70."),
    ("Your application", "Your application has been received. We need your start date and desired hours."),
    ("Your application", "Thank you for applying. We regret to say the search is over."),
    ("Your application", "Thank you for applying. A drug test kit is on its way to you."),
    ("Your application", "Thank you for applying. The shift you asked for is taken. Nights are open if you want them."),
    ("Your application", "We received your application. Our welding test is held each morning; wear boots."),
    ("Your application", "Thanks for applying. I read your resume and have a job in mind for you. Sam"),
    ("Your application", "Your application has been received. Your file has been sent back to you for corrections."),
    ("Your application", "Thank you for applying. We filled it last week."),
    ("Your application", "Your application was received. Watch the safety film at this link before your visit."),
    ("Your application", "Thank you for applying. We'd be glad to have you on the crew."),
    ("Your application", "Thanks for applying. Your application was turned down by our system."),
    ("Your application", "Thank you for applying. Your resume shows no welding. Is that right?"),
    ("Your application", "We received your application. The pay for this job has changed to $18."),
    ("Your application", "Thank you for applying. Our recruiter Dana has sent you a calendar hold."),
    ("Your application", "Your application has been received. A hiring manager viewed it and asked for your portfolio."),
    ("Your application", "Thank you for applying. Unfortunately, we have decided not to continue."),
    ("Your application", "We received your application. This opening was cancelled."),
    ("Your application", "Thanks for applying. You are not eligible for this job because of your answers."),
    ("Your application", "Thank you for applying. Your application has been declined."),
    ("Your application", "Thank you for your application. The position was offered to somebody else."),
    ("Your application", "Thank you for applying. We're only able to consider local applicants for this role."),
    ("Your application", "We received your application. Another person has accepted this job."),
    ("Your application", "Thank you for applying. You will not be interviewed."),
    ("Your application", "Thanks for applying. Please join us for a group interview."),
    ("Your application", "We received your application. Tap here to pick your interview slot."),
    ("Your application", "We have your application. Dana would like to see you in person."),
    ("Your application", "Thanks for applying. You're invited to visit our plant."),
    ("Your application", "Your application has been received. A phone interview has been scheduled for you."),
    ("Your application", "Your application was received. We'd like to move ahead with you."),
    ("Your application", "Thank you for applying. Congratulations, you made the cut."),
    ("Your application", "Thanks for applying. Let's talk! Call 608 555 0142."),
    ("Your application", "Your application has been received. Take the reading and math test before your application can go further."),
    ("Your application", "Thank you for applying. An online test has been sent to you."),
    ("Your application", "We received your application. Complete the personality survey to be considered."),
    ("Your application", "Thanks for applying. The next part is a timed typing check."),
    ("Your application", "We received your application. Log in to upload your certificate."),
    ("Your application", "Thanks for applying. Your application needs a signature."),
    ("Your application", "We have your application. Our form did not save your phone number."),
    ("Your application", "Thank you for applying. How soon could you start?"),
    ("Your application", "We received your application. Which location do you prefer?"),
    ("Your application", "Thanks for applying. Would you consider nights?"),
    ("Your application", "We received your application. Are you still interested in the job?"),
    ("Your application", "Thank you for applying. What pay are you looking for?"),
    ("Your application", "Your application has been received. Do you own steel-toe boots?"),
    ("Your application", "Thanks for applying. We have a question about your last job."),
    ("Your application", "We received your application. You're next in line for the welding test on site."),
    ("Your application", "Thanks for applying. The manager wants you in for a trial shift."),
    ("Your application", "Your application has been received. Somebody from our office will be calling you this afternoon."),
    ("Your application", "Thank you for applying. Pay starts at $18 and we want to know if that suits you."),
    ("Your application", "We received your application. This job is no longer being filled."),
    ("Your application", "Thank you for applying. Sadly your application came too late."),
    ("Your application", "Your application was received. Verify your phone number to go on."),
    ("Your application", "Thanks for applying. We'd like to set up a time to talk."),
    ("Your application", "Thank you for applying. We are passing on your application."),
    ("Your application", "We received your application. Schedule your visit here: this link."),
    ("Your application", "Thank you for applying. The team loved your resume. Expect a call from Dana."),
    ("Your application", "Your application has been received. There is one form left for you to fill in."),
    ("Your application", "Thank you for applying. We've put you forward for the lead job as well. OK with you?"),
    ("Your application", "We received your application. You need to be fingerprinted first."),
    ("Your application", "Thanks for applying. We will not go any further with it."),
    ("Your application", "Your application has been received. Come to the side door at noon and ask for Dana."),
    ("Your application", "Thank you for applying. One of your answers was left blank."),
    ("Your application", "Thanks for applying. The job went to a person inside the company."),
    ("Your application", "We received your application. Is a night shift OK?"),
    ("Your application", "Thank you for applying. We think you'd do well here. When can we see you?"),
    ("Your application", "Your application has been received. You have a new message from the hiring manager in your account."),
    ("Your application", "Thanks for applying. Before you can go on, watch this and answer the questions after it."),
    ("Your application", "Thank you for applying. We've closed the search."),
    ("Your application", "We received your application. The recruiter will meet you at the job center on January 8."),
)
