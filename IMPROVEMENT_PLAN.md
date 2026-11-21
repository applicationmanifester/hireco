# Hireco Feature Improvement Plan

## 1. User Profile Enhancements
- [ ] Extended profile fields (portfolio URL, Twitter, Dribbble, Behance, Medium, StackOverflow)
- [ ] Work experience timeline (company, role, dates, description)
- [ ] Education history (degree, institution, graduation year)
- [ ] Certifications & licenses
- [ ] Languages spoken
- [ ] Availability status (actively looking, open to offers, not looking)
- [ ] Salary expectations (range, currency, equity preference)
- [ ] Preferred work modes, locations, job types
- [ ] Profile completeness score & suggestions
- [ ] Public profile view with privacy controls

## 2. Resume Management System
- [ ] Resume versioning (multiple resumes per user)
- [ ] Resume templates (ATS-friendly, creative, minimal)
- [ ] Resume parser improvements (better extraction, section detection)
- [ ] Resume sharing (public link, password-protected, expiring)
- [ ] Resume download (PDF, DOCX, JSON)
- [ ] Resume analytics (views, downloads, fit scores over time)
- [ ] Resume builder UI (step-by-step guided creation)
- [ ] Import from LinkedIn (PDF upload + parse)
- [ ] Skill gap analysis against target roles
- [ ] Resume optimization suggestions

## 3. Employer / Job Hiring Features
- [ ] Employer dashboard (posted jobs, applicants, pipeline)
- [ ] Job management (edit, close, repost, archive, duplicate)
- [ ] Applicant tracking (stages: applied → screening → interview → offer → hired/rejected)
- [ ] Candidate profiles with resume preview
- [ ] Bulk actions (shortlist, reject, message)
- [ ] Interview scheduling (calendar integration)
- [ ] Company profile management (logo, description, benefits, culture)
- [ ] Team collaboration (invite hiring managers, notes, ratings)
- [ ] Job posting analytics (views, applies, source tracking)
- [ ] Employer branding (custom career page, employer verification)
- [ ] ATS integration (Greenhouse, Lever, Workday sync)

## 4. Follow/Unfollow & Networking
- [ ] Connection suggestions (mutual connections, same company, similar skills)
- [ ] Network analytics (connection growth, engagement)
- [ ] Follow notifications (in-app, email, push)
- [ ] Block/report users
- [ ] Endorsements & recommendations
- [ ] Skill endorsements
- [ ] Connection strength indicator
- [ ] Alumni network (same university/company)
- [ ] Event-based networking (virtual job fairs, meetups)

## 5. Messaging & Communication
- [ ] Real-time chat (WebSocket) - already has ws_manager
- [ ] Message reactions (emoji)
- [ ] Message threading/replies
- [ ] File attachments (resume, portfolio, images)
- [ ] Voice messages
- [ ] Message search
- [ ] Conversation archiving/pinning
- [ ] Read receipts & typing indicators
- [ ] Group conversations (hiring team + candidate)
- [ ] Message templates (quick replies)
- [ ] Do not disturb / status

## 6. AI-Powered Matching & Recommendations
- [ ] Job recommendations for candidates
- [ ] Candidate recommendations for employers
- [ ] Skill gap analysis with learning paths
- [ ] Salary benchmarking
- [ ] Market insights (demand, competition, trends)
- [ ] Interview preparation (questions, tips)
- [ ] Cover letter generation (already exists)
- [ ] Resume optimization suggestions

## 7. Frontend Pages to Create/Update
- [ ] `/profile` - Enhanced profile editor
- [ ] `/profile/[username]` - Public profile view
- [ ] `/resume` - Resume dashboard
- [ ] `/resume/[id]` - Resume detail/view
- [ ] `/resume/builder` - Resume builder
- [ ] `/employer/dashboard` - Employer dashboard
- [ ] `/employer/jobs` - Job management
- [ ] `/employer/candidates` - Candidate pipeline
- [ ] `/employer/analytics` - Hiring analytics
- [ ] `/network` - Network directory with filters
- [ ] `/network/connections` - My connections
- [ ] `/network/requests` - Pending requests
- [ ] `/messages` - Enhanced messaging
- [ ] `/settings` - Account settings

## 8. Database Schema Extensions
- [ ] User profile extensions (experience, education, certifications)
- [ ] Resume versions table
- [ ] Employer/company profiles table
- [ ] Job applications table (extended)
- [ ] Interview scheduling table
- [ ] Message attachments table
- [ ] Notifications table
- [ ] Analytics events table

## 9. API Endpoints to Add
- [ ] Profile CRUD with validation
- [ ] Resume CRUD + versioning
- [ ] Employer dashboard endpoints
- [ ] Job application management
- [ ] Interview scheduling
- [ ] Network suggestions
- [ ] Real-time messaging (WebSocket)
- [ ] Notifications
- [ ] Analytics export