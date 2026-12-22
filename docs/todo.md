# EmuVista TODO

## AgentSoul

- [ ] Decouple short-term memory retention from DSH Step counts. Compare elapsed simulation time, competing information, importance and unfinished activities.
- [ ] Check whether repeated tool reads or an empty observation should consume a retention round.
- [ ] Revisit the time spent on cognition when simulation speed changes. For now each update uses its input timestamp.
- [ ] Evaluate thresholds, repeat intervals and recovery for ongoing needs. Distinguish an intention to meet a need from evidence that it was met.
- [ ] Verify that older cognitive references do not influence later decisions after context compression or session recovery.
- [ ] Restore resident state, short-term context and outstanding stimuli together with long-term memory and the DSH session.

## New Systems

### P0 — Essential Services

- [ ] Manufacturing and production planning
- [ ] Procurement, wholesale and supply chains
- [ ] Warehousing and inventory
- [ ] Job listings, applications and hiring
- [ ] Employment contracts, attendance and payroll
- [ ] Government identity and civil registration
- [ ] Business registration and licensing
- [ ] Personal and corporate taxes
- [ ] Housing, rentals and property sales
- [ ] Water, electricity and gas billing
- [ ] Restaurants and food delivery
- [ ] Grocery stores and supermarkets
- [ ] Mobile numbers, SMS and broadband
- [ ] Maps and navigation
- [ ] Parcel delivery and tracking
- [ ] Web search within the simulated Internet
- [ ] News and public information

### P1 — Everyday Services

- [ ] Freelance jobs and contract work
- [ ] Social security, pensions and benefits
- [ ] Government budgets and spending
- [ ] Public service applications and appointments
- [ ] Government announcements and emergency alerts
- [ ] Population, employment and price statistics
- [ ] Property management and maintenance
- [ ] Home repairs and cleaning
- [ ] Secondhand marketplace
- [ ] Public transit and ticketing
- [ ] Ride hailing
- [ ] Weather forecasts and alerts
- [ ] Website hosting and publishing
- [ ] Public encyclopedia
- [ ] Forums and Q&A
- [ ] Video sharing and subscriptions
- [ ] Hospitals, clinics and pharmacies
- [ ] Health, property and accident insurance
- [ ] Schools, online courses and certification
- [ ] Events and ticket sales
- [ ] Credit reporting
- [ ] Personal budgeting and expense tracking
- [ ] Shared calendars and invitations
- [ ] Address books
- [ ] Neighborhood services and mutual aid
- [ ] Electronic contracts and signatures

### P2 — Additional Services

- [ ] Agriculture and food production
- [ ] Energy production and distribution
- [ ] Dispute resolution and courts
- [ ] Government procurement and bidding
- [ ] Equipment rentals and bike sharing
- [ ] Rail, flight and hotel reservations
- [ ] Vehicle sales, parking and maintenance
- [ ] Short videos and live streaming
- [ ] Online advertising
- [ ] App stores
- [ ] Health tracking, elder care and nursing
- [ ] Music, games, books and libraries
- [ ] Sports, fitness and hobby groups
- [ ] Investment funds and wealth management
- [ ] Crowdfunding and donations
- [ ] Central banking and monetary policy
- [ ] Dating and matchmaking
- [ ] Household management and shared expenses
- [ ] Volunteering and community projects

## Existing Systems and Skills

### Domain

- [ ] Add a resident Skill for domain registration, renewal and DNS management.

### Email

- [ ] Send to multiple recipients and support Cc and Bcc.
- [ ] Send and download attachments, including files from the cloud drive.
- [ ] Save, edit and send drafts.
- [ ] Review junk mail and mark messages as spam or legitimate.
- [ ] Browse Trash and restore messages.
- [ ] Filter searches by date range.
- [ ] Read long messages in sections and offer a plain-text view of HTML mail.

### Bank

#### Customer website features to add to the Bank Skill

- [ ] Transfer money between the customer's own accounts in the same currency.
- [ ] Add a beneficiary and transfer money to another customer at the same bank. Let the resident read and enter the email verification code.

#### Features to support in both the bank and its Skill

- [ ] Issue a supplementary debit card to another resident with spending limits set by the primary holder.
- [ ] Open and manage a joint account with separate logins and agreed withdrawal rules.
- [ ] Link accounts in different currencies to one debit card and show which account funds a payment.
- [ ] Open a term deposit, check its rate and maturity date, and choose withdrawal or renewal.
- [ ] Buy and sell foreign currency between accounts. Show the exchange rate, fees and amount to be credited before confirmation.

### Shop

- [ ] Support file delivery through Cloud Drive, service bookings and physical shipments with tracking.
- [ ] Browse a seller's storefront and contact the seller through Chat.
- [ ] Search and paginate past downloads.
- [ ] Suggest related products based on the resident's interests.
- [ ] Let stores set an unpaid order deadline and notify the buyer before automatic cancellation.
- [ ] Keep a shopping cart and save favorite products across visits.
- [ ] Read and write product reviews after a purchase.
- [ ] Apply coupons and preview discounts at checkout.
- [ ] Request refunds and track how much was returned to the original payment method.

### Chat

- [ ] Create group chats, invite people and manage membership.
- [ ] Send pictures, files and voice messages.
- [ ] Quote, forward or recall a message.
- [ ] Search message history.
- [ ] Block unwanted contacts, mute conversations and pin important chats.
- [ ] Update a public nickname and profile picture.

### Cloud Drive

- [ ] Browse Trash and restore deleted files.
- [ ] View and restore earlier file versions.
- [ ] Create public links with passwords and expiration dates.
- [ ] Mark files and folders as favorites.
- [ ] Inspect storage usage and manage quotas.
- [ ] Sync selected folders across devices.
- [ ] Edit documents online with other residents.

## Physical World Integration

- [ ] Track hunger, thirst, fatigue, sleep and health.
- [ ] Connect resident locations and movement to maps, transit and deliveries.
- [ ] Track item ownership, delivery, consumption and wear.
- [ ] Connect homes and occupancy to utility usage.
- [ ] Connect weather to travel and energy demand.
