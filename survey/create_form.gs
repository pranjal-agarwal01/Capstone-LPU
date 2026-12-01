/**
 * Builds the Part 2 RMS survey as a Google Form in your Google Drive.
 *
 * 1. Open https://script.google.com, start a new project and paste this file in.
 * 2. Run createRmsSurvey and allow the permissions it asks for (it only creates a form).
 * 3. Open the execution log: it prints the link to share and the link to edit the form.
 *
 * Keep the "Q1." to "Q12." prefixes if you reword a question: analysis/survey_stats.py
 * finds the columns by them. Keep the answer options as they are, or update the
 * matching lists in that script.
 */

const MASTER_CATEGORIES = [
  'Academics',
  'Administrative Office(Students)',
  'Admissions',
  'Division of Research and Development',
  'Examination',
  'External Agency Scholarships and Credit Card Schemes',
  'Fee and Accounts',
  'International Affairs',
  'IT-Network/Internet/Wi-fi/UMS',
  'Library',
  'PEP (Centre for Professional Enhancement)',
  'Ph.D - Centre for Research Degree Programmes',
  'Ph.D - Research Degree Evaluation Cell',
  'Placements (Career Services)',
  'Records and Certificates',
  'Residential Services',
  'Security and Safety',
  'Student Relationship (DSR)',
  'Student Services',
];

const NO_PERSONAL_DETAILS = 'Do not include names, registration numbers or phone numbers.';

function createRmsSurvey() {
  const form = FormApp.create('RMS requests: did yours reach the right desk?');
  form.setDescription(
    "A 3-minute anonymous survey for a final-year capstone project on the university's RMS. " +
    'It asks how often requests reach the wrong department and how long that costs. ' +
    'Do not write your name, registration number or phone number anywhere in this form.');
  form.setCollectEmail(false);
  form.setProgressBar(true);
  form.setConfirmationMessage('Thank you. Your answers help us get RMS requests to the right desk.');

  form.addMultipleChoiceItem()
    .setTitle('Q1. Which year are you in?')
    .setChoiceValues(['1st year', '2nd year', '3rd year', '4th year or later', 'Postgraduate or PhD'])
    .setRequired(true);

  // Choices are set at the end, once the sections they jump to exist.
  const requestCount = form.addMultipleChoiceItem()
    .setTitle('Q2. How many RMS requests have you raised in the last 12 months?')
    .setRequired(true);

  const recentSection = form.addPageBreakItem()
    .setTitle('Your most recent request')
    .setHelpText(
      'Think of your most recent RMS request that was not a room repair (fan, light, plumbing, ' +
      'carpentry). If all your requests were repairs, think of the most recent repair.');

  form.addListItem()
    .setTitle('Q3. Which Master Category did you file it under?')
    .setChoiceValues(MASTER_CATEGORIES.concat(
      ['Maintenance / Electrical complaint', 'Something else', "I don't remember"]))
    .setRequired(true);

  form.addMultipleChoiceItem()
    .setTitle('Q4. When you submitted it, how sure were you about the Category and Sub Category?')
    .setChoiceValues([
      'Sure it was right',
      'Fairly sure',
      'I guessed',
      'Nothing fitted, so I picked a general option like "Any other issue"',
    ])
    .setRequired(true);

  form.addMultipleChoiceItem()
    .setTitle('Q5. What happened to it?')
    .setChoiceValues([
      'Answered by the first department, no forwarding',
      'Forwarded to another department or person once',
      'Forwarded two or more times',
      'Closed, and I was told to contact or visit someone else',
      'It is still not answered',
      "I don't know",
    ])
    .setRequired(true);

  form.addMultipleChoiceItem()
    .setTitle('Q6. How long did it take to get an answer that actually helped?')
    .setChoiceValues([
      'Same day', '1-2 days', '3-4 days', '5-7 days', '8-14 days', 'More than 14 days',
      'I never got a useful answer',
    ])
    .setRequired(true);

  form.addMultipleChoiceItem()
    .setTitle('Q7. Did the request have a deadline (placement drive, exam, fee last date, form submission)?')
    .setChoiceValues([
      'No deadline',
      'Yes, and the answer came before the deadline',
      'Yes, but the answer came after the deadline',
      'Yes, and it was never answered',
    ])
    .setRequired(true);

  form.addParagraphTextItem()
    .setTitle('Q8. In a line or two, what was it about? If it was forwarded, which department finally handled it?')
    .setHelpText(NO_PERSONAL_DETAILS);

  const generalSection = form.addPageBreakItem().setTitle('RMS in general');

  form.addScaleItem()
    .setTitle('Q9. How easy is it to find the right Master Category, Category and Sub Category?')
    .setBounds(1, 5)
    .setLabels('Very easy', 'Very hard')
    .setRequired(true);

  form.addMultipleChoiceItem()
    .setTitle("Q10. Have you ever not raised an RMS because you couldn't work out which category to pick?")
    .setChoiceValues(['Never', 'Once', 'More than once'])
    .setRequired(true);

  form.addMultipleChoiceItem()
    .setTitle('Q11. Would you rather describe the problem in your own words and let RMS pick the category (you could still change it)?')
    .setChoiceValues(['Yes', 'No', 'Not sure'])
    .setRequired(true);

  form.addParagraphTextItem()
    .setTitle('Q12. Anything else about where your RMS requests end up?')
    .setHelpText(NO_PERSONAL_DETAILS);

  // Students with no requests skip straight to the general questions.
  requestCount.setChoices([
    requestCount.createChoice('None', generalSection),
    requestCount.createChoice('1-2', recentSection),
    requestCount.createChoice('3-5', recentSection),
    requestCount.createChoice('6-10', recentSection),
    requestCount.createChoice('More than 10', recentSection),
  ]);

  Logger.log('Share this link: ' + form.getPublishedUrl());
  Logger.log('Edit the form: ' + form.getEditUrl());
}
