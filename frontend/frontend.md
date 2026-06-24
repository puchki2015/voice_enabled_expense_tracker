# Frontend Plan: Voice-Enabled Expense Tracker

## Goal
Build a React frontend with Vite and CSS that provides a polished landing experience, email-based sign up/sign in, and a protected expense dashboard where users can view and manage their expenses after login.

The frontend should feel modern, fast, and deliberate. It should be simple enough for an MVP, but designed with clean structure so it can grow without becoming hard to maintain.

## Core User Flow
1. User lands on the public marketing page.
2. User sees the product value quickly and is prompted to sign up or sign in with email.
3. User authenticates successfully.
4. User is redirected to the protected `Expense` page.
5. The `Expense` page displays the user's expense data, summary information, and actions for reviewing or managing entries.

## Tech Stack
- React
- Vite
- CSS
- React Router for navigation
- Fetch or Axios for API calls
- Local component state and app-level auth state
- Optional context provider for auth/session handling

## Product Pages

### 1. Landing Page
This is the public entry point.

Purpose:
- Introduce the app clearly
- Explain the voice-enabled expense tracking concept
- Encourage the user to sign up or sign in
- Build trust with a clean, focused design

Suggested content:
- Hero headline
- Short supporting copy
- Primary call to action: `Sign in`
- Secondary call to action: `Create account`
- Feature highlights
- Simple product preview section
- Footer with minimal links

### 2. Authentication Page
Use the same visual system as the landing page, but keep the auth flow focused.

Requirements:
- Email input
- Password input
- Sign up / sign in mode toggle, or separate tabs
- Validation messages
- Submit button with loading state
- Password visibility toggle if needed
- Clear success and error feedback

Behavior:
- Users sign up with email and password
- Users sign in with existing credentials
- On success, redirect to the `Expense` page
- Persist session state so refreshes keep the user logged in

### 3. Expense Page
This is the protected application screen shown after login.

Primary purpose:
- Show the user their expense data clearly
- Make it easy to review spending
- Support the voice-driven nature of the product

Suggested sections:
- Page header with user identity and logout action
- Summary cards
- Recent expenses list
- Monthly breakdown or category breakdown
- Empty state when no expenses exist
- Optional quick action area for future features

## Visual Design Direction
The UI should not look like a generic dashboard template.

Design goals:
- Clean and calm, but not bland
- Strong hierarchy
- Clear spacing and alignment
- Good contrast and readable typography
- A visual identity that suggests clarity, money tracking, and voice interaction

Recommended design principles:
- Use a defined color palette with CSS variables
- Choose one display font and one body font, or a carefully selected single family
- Make buttons and cards feel tactile and intentional
- Avoid dense layouts
- Use whitespace to make the app feel premium and easy to scan
- Use subtle gradients, soft shadows, or layered surfaces instead of flat blocks

## Suggested Style System

### Color Roles
- Background
- Surface
- Surface elevated
- Primary accent
- Secondary accent
- Text primary
- Text secondary
- Border
- Success
- Error
- Warning

### Typography
- Large expressive hero heading on the landing page
- Clear, compact section headings
- Highly legible body copy
- Strong numeric styling for expense totals

### Layout
- Centered landing page hero on large screens
- Responsive two-column auth layout on desktop if useful
- Dashboard layout with a main content column and summary panels
- Mobile-first stacking for smaller screens

### Motion
- Subtle fade and slide transitions on page load
- Gentle hover states on cards and buttons
- Fast but not distracting feedback on auth success or loading

## Responsive Behavior
The app must work well on desktop and mobile.

Desktop:
- Landing page can use a split or layered layout
- Auth form can sit beside a visual or feature panel
- Expense page can show summary cards in a grid

Mobile:
- Stack sections vertically
- Keep primary action buttons full width
- Keep spacing generous enough for touch input
- Avoid cramped lists or tiny text

## Navigation Structure
Use route-based navigation.

Public routes:
- `/`
- `/signin`
- `/signup`

Protected routes:
- `/expense`

Routing behavior:
- If the user is not authenticated, protected routes redirect to sign in
- If the user is already authenticated and visits sign in or sign up, redirect to `Expense`
- Keep route guards simple and explicit

## Authentication Design
The auth system should feel straightforward and trustworthy.

Design requirements:
- Email-first experience
- Minimal required fields
- Clear form labels
- Visible validation hints
- Password field protection
- Loading state on submit
- Friendly but precise errors

Implementation notes:
- Store auth token or session data securely in app state
- Persist login across refresh using a safe storage strategy
- Centralize auth status so the app can easily know whether to show public or private pages

## Expense Page Content
The `Expense` page should show the user the important information immediately.

Recommended components:
- Total spending card
- Monthly summary card
- Category breakdown
- Recent expenses table or list
- Date grouping if needed
- No-data empty state with helpful guidance

Good dashboard behavior:
- Show the newest or most relevant items first
- Format currency consistently
- Keep rows easy to scan
- Use icons or labels sparingly and only where they improve clarity

## Component Breakdown

### Shared Components
- `AppShell`
- `Header`
- `Button`
- `Input`
- `Card`
- `Badge`
- `Modal`
- `LoadingState`
- `EmptyState`
- `Toast` or inline feedback component

### Landing Page Components
- `HeroSection`
- `FeatureGrid`
- `HowItWorksSection`
- `TrustSection`
- `Footer`

### Auth Components
- `AuthForm`
- `AuthTabs` or `AuthModeSwitch`
- `PasswordField`
- `FormError`

### Expense Page Components
- `ExpenseSummary`
- `ExpenseList`
- `ExpenseRow`
- `ExpenseFilters`
- `CategoryBreakdown`
- `RecentActivity`

## State Management
Keep the first version simple.

Recommended state slices:
- `auth`
- `user`
- `expenses`
- `ui`

Rules:
- Keep network state separate from view state
- Keep auth state centralized
- Avoid overengineering with complex global state if React context is enough
- Only introduce more advanced state tooling if the app outgrows the simple approach

## API Integration
The frontend should be built to talk to the backend cleanly.

Expected responsibilities:
- Submit auth requests
- Store session data after login
- Fetch the authenticated user's expense data
- Handle loading and error states properly

Recommended approach:
- Put API calls in a dedicated service file
- Keep components focused on rendering and interaction
- Normalize backend responses before passing data deeply into the UI

## Empty and Error States
These states matter as much as the happy path.

Empty states:
- No account created yet
- Logged in but no expenses exist
- Failed to load expense data

Error states:
- Invalid email or password
- Network failure
- Session expired
- API error while fetching expenses

Design rule:
- Errors should be visible, specific, and actionable
- Empty states should help the user understand what to do next

## Accessibility Requirements
Accessibility should be built in from the start.

Requirements:
- Semantic HTML
- Proper form labels
- Keyboard navigation support
- Good color contrast
- Visible focus states
- Screen-reader-friendly error messages
- Buttons and interactive elements must have clear names

## Folder Structure Suggestion

```text
frontend/
  frontend.md
  src/
    assets/
    components/
    pages/
    routes/
    services/
    styles/
    context/
    hooks/
    utils/
    main.jsx
    App.jsx
```

Suggested page files:
- `src/pages/LandingPage.jsx`
- `src/pages/SignInPage.jsx`
- `src/pages/SignUpPage.jsx`
- `src/pages/ExpensePage.jsx`

## Implementation Phases

### Phase 1: Project Setup
- Create the Vite app
- Add routing
- Add CSS foundation and design tokens
- Set up folder structure

### Phase 2: Public Experience
- Build the landing page
- Add CTA buttons
- Add responsive layout and hero visuals

### Phase 3: Authentication
- Build sign up and sign in pages
- Add validation
- Connect to backend auth endpoints
- Handle redirects after login

### Phase 4: Protected App
- Build the `Expense` page
- Fetch and display expense data
- Add loading and error handling
- Add logout behavior

### Phase 5: Polish
- Refine spacing, motion, and typography
- Test mobile layouts
- Improve empty states and accessibility

## Design Quality Checklist
- Landing page has a clear value proposition
- Auth flow is short and low-friction
- Expense page is readable at a glance
- Mobile layout works without horizontal scrolling
- Loading states exist for all async actions
- Errors are understandable
- Typography and spacing feel intentional
- Buttons and cards are visually consistent

## Notes for Future Growth
This frontend should be built so it can later support:
- Voice call playback or call history
- Expense editing and deletion
- Charts and monthly analytics
- User profile settings
- Multiple devices and session management

The initial version should stay focused on the main user flow:
landing page -> authentication -> expense dashboard.
