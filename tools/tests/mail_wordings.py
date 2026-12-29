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
