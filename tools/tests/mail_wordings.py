"""The family of rejection and receipt wordings (#752), as whole mails: (subject, text, what it should be read as).

`test_mailtext` holds `reply_kind` to them, and `test_inbox` holds the mail check to dropping no rejection. Every mail
is made up, in the wording hiring systems and recruiters use. "" is mail the rules needn't settle: it's shown, with no
label. Add a new wording here, with one on the
other side that it mustn't catch, before changing a rule for it.
"""
import support  # noqa: F401  Points PYRITE_HOME at a throwaway workspace before anything from pyrite loads.

from pyrite.mailtext import RECEIPT, REJECTION

YOURS = "Your application to Contoso"
INTERVIEWED = "Your interview with Contoso"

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
)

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
    (YOURS, "We received your application and would love to meet you. Let me know if Tuesday works for an interview."),
    # A receipt's subject over someone who wants something (#845).
    ("Thank you for applying to Contoso", "Thank you for applying. We'd like to meet you on Thursday."),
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
    (YOURS, "We're moving forward with other candidates in parallel, and we'd like to invite you to the final interview."),
)
# The other side of those: turned down, in mail that also invites you to something, or speaks of the interview you had.
STILL_REJECTIONS = (
    (YOURS, "We've decided not to move forward. We'd be happy to offer feedback on your interview."),
    (YOURS, "We won't be moving forward with your application. We'd love to stay in touch, and invite you to join our talent community."),
    (YOURS, "You were not selected. We'd like to thank you for your availability and for the time you spent talking with us."),
    (YOURS, "The position has been filled. If another role opens, we'd love to talk with you."),
    (YOURS, "Following your interview on Monday, we've decided to go with another candidate. We want to wish you well."),
    (YOURS, "Your application was not successful. We're pleased to invite you to our open day in May."),
)
