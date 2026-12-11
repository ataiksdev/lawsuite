// Terms of Service and Privacy Policy shown at /#/terms and /#/privacy.
//
// DRAFT v1.0 for legal review. Fill in every value in LEGAL_ENTITY before
// these pages go to production; anything still in [square brackets] is a
// placeholder. Change LEGAL_VERSION and LEGAL_EFFECTIVE_DATE whenever the
// text changes, and tell existing customers about material changes.

export const LEGAL_VERSION = '1.0 (draft)';
export const LEGAL_EFFECTIVE_DATE = '1 January 2027';

export const LEGAL_ENTITY = {
  name: 'AESIR TECHNOLOGIES',
  rcNumber: '[RC number to be added]',
  address: '[Street address], Wuse, Abuja, Nigeria',
  privacyEmail: 'privacy@lawmate.com.ng',
  supportEmail: 'support@lawmate.com.ng',
  dpoName: '[Data Protection Officer name]',
};

/** A section is a heading followed by paragraphs (strings) and bullet lists (string arrays). */
export interface LegalSection {
  heading: string;
  blocks: (string | string[])[];
}

export interface LegalDocument {
  title: string;
  intro: string;
  sections: LegalSection[];
}

const e = LEGAL_ENTITY;

export const PRIVACY_POLICY: LegalDocument = {
  title: 'Privacy Policy',
  intro:
    `This policy explains how ${e.name} ("Lawmate", "we", "us") handles personal data when you use the Lawmate ` +
    'practice management service at lawmate.com.ng and its apps (the "Service"). It is written to meet the ' +
    'Nigerian Data Protection Act 2023 (NDPA) and the directions of the Nigeria Data Protection Commission (NDPC).',
  sections: [
    {
      heading: '1. Who is responsible for your data',
      blocks: [
        'Lawmate has two roles, depending on whose data it is:',
        [
          'Account data. For the details of the people who sign up and use Lawmate (names, email addresses, login and billing records), Lawmate is the data controller.',
          'Firm data. For the information a law firm, chambers or legal department puts into Lawmate about its own clients, matters, documents, tasks and invoices, the firm is the data controller and Lawmate is its data processor. We process that data only to provide the Service to the firm and on the firm\'s instructions, as set out in our Terms of Service.',
        ],
        'If you are a client of a firm that uses Lawmate and want to exercise your rights over information the firm holds about you, please contact that firm directly. We will help the firm respond.',
        `Contact: ${e.name}, RC ${e.rcNumber}, ${e.address}. Email: ${e.privacyEmail}. Data Protection Officer: ${e.dpoName}.`,
      ],
    },
    {
      heading: '2. What we collect',
      blocks: [
        [
          'Account details: your name, email address, firm name, role, password (stored only as a one-way hash) and, if you turn it on, your two-factor authentication settings.',
          'Billing details: your plan, billing interval, invoices and payment status. Card and bank details are entered on Paystack\'s checkout and are held by Paystack, not by Lawmate. We receive a payment reference, the amount and the payment status, and Paystack may share limited card details such as the card type and last four digits.',
          'Firm data: whatever your firm chooses to record, for example client names and contact details, matter details, notes, tasks, calendar entries, time and fee records, invoices and documents.',
          'Google Workspace data, only if your firm connects it: your Google account email and profile, and access to the Google Drive files and folders that Lawmate creates or that you open with it, and to the Calendar events you send from Lawmate. Lawmate cannot see the rest of your Drive, and does not read your email. We use this access only to show, create and link those items inside Lawmate. We do not use Google data for advertising, and we do not sell it.',
          'Usage and security records: sign-in times, IP addresses, browser type, actions taken in the Service (audit and activity logs) and error logs.',
          'Messages you send us, for example support requests.',
        ],
      ],
    },
    {
      heading: '3. Why we use it and our lawful basis',
      blocks: [
        [
          'To provide the Service you or your firm signed up for, including accounts, matters, documents, reminders, notifications and email (performance of a contract).',
          'To take payment and manage subscriptions, renewals and failed payments (performance of a contract).',
          'To keep the Service secure, prevent fraud and abuse, and keep audit trails (legitimate interests, and our legal obligations).',
          'To send service messages such as trial reminders, payment receipts and security alerts (performance of a contract). We will only send marketing emails with your consent, and you can opt out at any time.',
          'To improve the Service using aggregated usage statistics that do not identify you (legitimate interests).',
          'To meet our obligations under Nigerian law, including tax and accounting records (legal obligation).',
        ],
      ],
    },
    {
      heading: '4. Who we share it with',
      blocks: [
        'We do not sell personal data. We share it only with service providers that help us run Lawmate, under contracts that require them to protect it and use it only for our instructions:',
        [
          'Supabase (database and file storage), hosted in the European Union (Ireland).',
          'Render (application servers), hosted in the United States and the European Union.',
          'Vercel (website hosting and privacy-friendly page analytics), global network.',
          'Paystack (payments), Nigeria.',
          'Resend (transactional email), United States.',
          'Google, only if your firm connects Google Workspace.',
        ],
        'We may also disclose data where Nigerian law requires it, for example in response to a valid court order, or to protect the rights, property or safety of our users or the public. Where the law allows, we will tell the affected firm first.',
      ],
    },
    {
      heading: '5. Transfers outside Nigeria',
      blocks: [
        'Some of our providers store or process data outside Nigeria, as listed above. Where we transfer personal data out of Nigeria, we do so only as the NDPA permits: to countries the NDPC recognises as having adequate protection, or under written contractual safeguards with the recipient, and we keep a record of the basis for each transfer.',
        '[LEGAL REVIEW REQUIRED: confirm the transfer basis for each provider, and whether to move the primary database into Nigeria or Africa before launch.]',
      ],
    },
    {
      heading: '6. How long we keep it',
      blocks: [
        [
          'Account and firm data: for as long as the firm\'s account is open. When a firm closes its account, we delete or anonymise its data within 30 days, except where the law requires us to keep it. Deleted data may remain in encrypted backups for up to a further 35 days before it is overwritten.',
          'Billing and invoice records: for 6 years after the end of the financial year they relate to, to meet tax and company-law requirements.',
          'Security and audit logs: for up to [2 years].',
        ],
        'A firm can ask us for a copy of its data before closing its account. [LEGAL REVIEW REQUIRED: confirm these periods.]',
      ],
    },
    {
      heading: '7. How we protect it',
      blocks: [
        'Data is encrypted in transit (HTTPS) and at rest. Each firm\'s records are kept separate, so users of one firm cannot see another firm\'s data. Access tokens for connected Google accounts are encrypted. Sessions use secure, http-only cookies. Users can turn on two-factor authentication, and administrators control who in their firm can see what.',
        'Our staff do not look at firm data except when needed to provide support you have asked for, to keep the Service secure, or where the law requires it. Access is limited to the people who need it.',
        'If a personal data breach is likely to put people\'s rights at risk, we will notify the NDPC within 72 hours of becoming aware of it, and we will tell affected firms without undue delay so that they can meet their own obligations.',
      ],
    },
    {
      heading: '8. Your rights',
      blocks: [
        'Under the NDPA you have the right to:',
        [
          'be told how your data is used (this policy);',
          'get a copy of your personal data;',
          'have inaccurate data corrected;',
          'have your data deleted, or its use restricted, in the cases the law provides;',
          'object to processing based on legitimate interests, and to direct marketing at any time;',
          'receive your data in a commonly used, machine-readable format and have it sent to another provider;',
          'withdraw consent at any time, where we rely on consent;',
          'not be subject to decisions based solely on automated processing that significantly affect you. Lawmate does not make such decisions.',
        ],
        `To use any of these rights, email ${e.privacyEmail}. We will respond within 30 days. If you are not satisfied with our response, you can complain to the Nigeria Data Protection Commission (ndpc.gov.ng).`,
      ],
    },
    {
      heading: '9. Cookies and similar technologies',
      blocks: [
        'Lawmate uses one cookie that is strictly necessary: a secure, http-only session cookie that keeps you signed in. We also store your preferences, such as theme and onboarding progress, in your browser\'s local storage. Our page analytics are aggregated and do not use cookies to track you across sites. We do not use advertising cookies.',
      ],
    },
    {
      heading: '10. Children',
      blocks: [
        'Lawmate is a service for legal professionals and organisations, and is not meant for anyone under 18. Firms may record information about minors as part of their legal work; when they do, they are responsible for having a lawful basis to do so.',
      ],
    },
    {
      heading: '11. Changes to this policy',
      blocks: [
        'We will post any changes on this page with a new effective date. If a change materially affects how we use personal data, we will tell account administrators by email or in the app before it takes effect.',
      ],
    },
  ],
};

export const TERMS_OF_SERVICE: LegalDocument = {
  title: 'Terms of Service',
  intro:
    `These terms are an agreement between ${e.name} ("Lawmate", "we", "us") and the law firm, chambers, company or ` +
    'other organisation that creates a Lawmate account (the "Customer", "you"). The person who accepts these terms ' +
    'confirms that they are authorised to bind the Customer. By creating an account or using the Service, you agree to these terms and to our Privacy Policy.',
  sections: [
    {
      heading: '1. The Service',
      blocks: [
        'Lawmate is software for managing a legal practice: clients, matters, tasks, documents, notes, calendars, fees, invoices and reports, with optional connections to Google Workspace (the "Service").',
        'Lawmate is a software tool. It does not provide legal advice or legal services, and nothing in the Service creates a lawyer-client relationship with Lawmate. You remain responsible for your professional work and for meeting your obligations under the Rules of Professional Conduct for Legal Practitioners and any other rules that apply to you.',
      ],
    },
    {
      heading: '2. Accounts and users',
      blocks: [
        [
          'You must give accurate information when you sign up and keep it up to date.',
          'You may invite users up to the number of seats in your plan. You are responsible for what your users do in your account, and for removing access when someone leaves your organisation.',
          'Keep passwords secure and tell us promptly at ' + e.supportEmail + ' if you suspect unauthorised access. We recommend turning on two-factor authentication.',
          'Users must be at least 18 years old.',
        ],
      ],
    },
    {
      heading: '3. Plans, trials and payment',
      blocks: [
        [
          'Plans, prices and limits are shown on our pricing page and in the app. Prices are in Nigerian Naira and [include/exclude] VAT. [LEGAL REVIEW REQUIRED: confirm VAT treatment.]',
          'New accounts may start with a free trial for the period shown at sign-up. When the trial ends, the account moves to the Free plan unless you subscribe to a paid plan.',
          'Paid plans are billed in advance, monthly or annually, through Paystack. Your subscription renews automatically at the end of each billing period at the price then in effect, until you cancel.',
          'If a renewal payment fails, we will tell you and give you a grace period of 7 days to update your payment details. If payment is still not made, your account moves to the Free plan.',
          'We may change prices with at least 30 days\' notice. A price change applies from your next renewal after the notice period.',
        ],
      ],
    },
    {
      heading: '4. Cancellation, downgrades and refunds',
      blocks: [
        [
          'You can cancel a paid plan at any time from the Billing page. Cancellation stops future renewals. You keep the paid plan until the end of the period you have already paid for, then the account moves to the Free plan.',
          'Payments are non-refundable, including for partly used periods, except where Nigerian law requires a refund or we decide otherwise in writing.',
          'If you move to a plan with lower limits, your existing data is kept, but you may not be able to add matters or users beyond the new plan\'s limits until you are back within them.',
        ],
      ],
    },
    {
      heading: '5. Your data',
      blocks: [
        'You own the data you and your users put into Lawmate ("Customer Data"). You give us permission to host, copy, process and display Customer Data only as needed to provide, secure and support the Service.',
        'For personal data in Customer Data, you are the data controller and Lawmate is your data processor. We will: process it only on your documented instructions, which are these terms and your use of the Service; keep it confidential and require the same of our staff; use the security measures described in our Privacy Policy; use only the sub-processors listed in the Privacy Policy, and tell you before adding new ones; help you respond to data subject requests and meet your security and breach-notification duties; tell you without undue delay after becoming aware of a breach affecting your data; and delete or return Customer Data when your account ends, as described in the Privacy Policy.',
        'You are responsible for having a lawful basis to collect and store the personal data you put into Lawmate, including information about your clients, and for the accuracy of that data.',
        'You can ask us for a copy of your data at any time while your account is open. [LEGAL REVIEW REQUIRED: whether to offer a separate Data Processing Agreement for larger firms and government departments.]',
      ],
    },
    {
      heading: '6. Confidentiality',
      blocks: [
        'We understand that Customer Data may include privileged and confidential client information. We will not access, use or disclose Customer Data except to provide and support the Service, to keep it secure, at your request, or where the law requires it. If we are legally required to disclose Customer Data, we will tell you first where the law allows, so that you can seek to protect privilege.',
      ],
    },
    {
      heading: '7. Acceptable use',
      blocks: [
        'You must not, and must not let anyone else:',
        [
          'use the Service for anything unlawful, including fraud, money laundering or breaches of the Cybercrimes (Prohibition, Prevention, etc.) Act 2015;',
          'upload malware, or try to break or get around the Service\'s security, or to access another customer\'s data;',
          'overload the Service, or scrape or copy it in an automated way except through features we provide;',
          'resell or sublicense the Service, or use it to build a competing product;',
          'upload content you do not have the right to store or share.',
        ],
        'We may suspend access if we reasonably believe these rules are being broken or the Service\'s security is at risk. Where we can, we will tell you first and give you a chance to fix the problem.',
      ],
    },
    {
      heading: '8. Third-party services',
      blocks: [
        'If you connect Google Workspace or another third-party service, your use of that service is governed by its own terms. We are not responsible for third-party services, and we may stop supporting a connection if the provider changes or withdraws it.',
      ],
    },
    {
      heading: '9. Availability and support',
      blocks: [
        'We work to keep the Service available and to fix problems quickly, but we do not promise that it will be uninterrupted or error-free. We may need planned maintenance, and we will try to schedule it at quiet times. Support is available by email at ' + e.supportEmail + '.',
        'We may improve and change the Service over time. We will not make changes that materially reduce the core functionality of a paid plan during a period you have paid for.',
      ],
    },
    {
      heading: '10. Intellectual property',
      blocks: [
        'Lawmate and its software, design and content belong to us or our licensors. We give you a non-exclusive, non-transferable right to use the Service during your subscription, in line with these terms. If you send us feedback, we may use it without any obligation to you.',
      ],
    },
    {
      heading: '11. Liability',
      blocks: [
        'Nothing in these terms limits liability that cannot be limited under Nigerian law, including liability for fraud.',
        'Subject to that, neither party is liable for indirect or consequential loss, or for loss of profits, revenue, goodwill or data that could have been avoided by keeping reasonable backups, and each party\'s total liability under these terms in any 12 months is limited to the fees you paid us in those 12 months.',
        '[LEGAL REVIEW REQUIRED: confirm the cap, and whether breaches of confidentiality and data protection should have a higher cap.]',
      ],
    },
    {
      heading: '12. Term and termination',
      blocks: [
        'These terms apply while you have an account. You can close your account at any time by contacting us. We may close an account on 30 days\' notice, or immediately if you seriously breach these terms and do not fix the breach within 14 days of our notice.',
        'When an account closes, you will have 30 days to ask us for a copy of your data, after which we delete it as described in the Privacy Policy. Sections 5, 6, 10, 11 and 13 continue to apply after termination.',
      ],
    },
    {
      heading: '13. Governing law and disputes',
      blocks: [
        'These terms are governed by the laws of the Federal Republic of Nigeria.',
        'If a dispute arises, both parties will first try to settle it through good-faith discussion for 30 days. If it is not settled, it will be referred to arbitration under the Arbitration and Mediation Act 2023 by a sole arbitrator, seated in Lagos, conducted in English. Either party may still go to court for urgent interim relief. [LEGAL REVIEW REQUIRED: confirm seat and rules.]',
      ],
    },
    {
      heading: '14. General',
      blocks: [
        [
          'We may update these terms. We will give at least 30 days\' notice of material changes by email or in the app. If you keep using the Service after a change takes effect, the new terms apply.',
          'You may not transfer this agreement without our consent. We may transfer it to a successor to our business, and will tell you if we do.',
          'If any part of these terms is found unenforceable, the rest remains in effect.',
          'These terms, the Privacy Policy and any order or plan details you accept form the whole agreement between us about the Service.',
          `Notices to us go to ${e.supportEmail}. Notices to you go to the email address of your account administrator.`,
        ],
      ],
    },
  ],
};
