# Graccount

Graccount is a specialized SaaS platform designed for Greek accounting firms. It acts as a "Digital Compliance Assistant" by monitoring state sources (Taxheaven, MITOS, Diavgeia) in real-time. It leverages AI to filter "noise," summarize complex legislation, extract deadlines, and automate task management, ensuring professionals never miss a regulatory change or deadline.

## Features
- **Centralized Dashboard**: Track updates, law changes, and deadlines all in one place.
- **AI-Powered Summaries**: Long legislative documents are condensed into 10-word summaries with actionable points.
- **Automated Deadline Extraction**: Deadlines are intelligently extracted and presented.
- **Client Filtering**: Tag clients (e.g. "HORECA") to prioritize relevant compliance cards.
- **Daily Briefing**: Configurable morning email with the latest urgent deadlines and new legislation.

## Architecture
- **apps/api**: Fastify Node.js Backend utilizing Prisma ORM with PostgreSQL. Handles Stripe billing, Client Filtering, and cron jobs.
- **apps/worker**: Python FastAPI backend responsible for scraping sources, parsing RSS feeds, and performing Prompt Engineering through OpenAI Structured Outputs to generate summaries and categorizations.

## Prerequisites
- Node.js (v20+)
- Python (v3.10+)
- PostgreSQL Database

## Getting Started

1. Install Node dependencies:
   ```bash
   npm install
   ```

2. Setup Environment Variables:
   Set up your `.env` files in `apps/api` and `apps/worker` referencing their respective `.env.example` configurations.

3. Database Migrations & Seeding:
   ```bash
   npm run db:migrate
   npm run db:seed
   ```

4. Launch the Application:
   Run both API and Worker processes simultaneously from the root directory:
   ```bash
   npm run dev:all
   ```
