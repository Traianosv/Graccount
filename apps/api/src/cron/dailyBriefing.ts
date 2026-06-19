import cron from 'node-cron';
import { Resend } from 'resend';
import { prisma } from '../lib/prisma.js';
import { config } from '../config/env.js';

const resend = new Resend(config.RESEND_API_KEY || 're_test_123');

/**
 * Sends a Daily Briefing email to all Standard and Enterprise users.
 * Runs every day at 07:00 AM (server timezone).
 */
export function startDailyBriefingCron() {
  cron.schedule('0 7 * * *', async () => {
    console.log('⏰ Running Daily Briefing Cron Job...');

    try {
      const yesterday = new Date();
      yesterday.setDate(yesterday.getDate() - 1);

      // 1. Fetch New & Urgent Articles from the last 24 hours
      const newArticles = await prisma.article.findMany({
        where: {
          publishedAt: { gte: yesterday },
          status: 'PROCESSED',
        },
        orderBy: { priority: 'asc' }, // URGENT first
      });

      if (newArticles.length === 0) {
        console.log('No new articles to report today.');
        return;
      }

      // 2. Fetch Users on Standard or Enterprise tiers with enabled preferences
      // Note: We also check BriefingPreference if it exists and is enabled
      const targetUsers = await prisma.user.findMany({
        where: {
          tenant: {
            subscriptions: {
              some: {
                tier: { in: ['STANDARD', 'ENTERPRISE'] },
                status: { in: ['ACTIVE', 'TRIALING'] }
              }
            }
          },
          OR: [
            { briefingPrefs: null },
            { briefingPrefs: { enabled: true } }
          ]
        },
        include: { briefingPrefs: true }
      });

      if (targetUsers.length === 0) {
        console.log('No eligible premium users to send briefing to.');
        return;
      }

      // 3. Construct HTML Template
      const urgentArticles = newArticles.filter(a => a.priority === 'URGENT');
      const standardArticles = newArticles.filter(a => a.priority !== 'URGENT');

      const htmlContent = `
        <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
          <h1 style="color: #1e3a8a;">Graccount Daily Briefing</h1>
          <p>Here are the latest regulatory changes and compliance updates from the last 24 hours.</p>
          
          ${urgentArticles.length > 0 ? `
            <h2 style="color: #dc2626;">🔴 URGENT DEADLINES & CHANGES</h2>
            <ul style="list-style-type: none; padding: 0;">
              ${urgentArticles.map(a => `
                <li style="margin-bottom: 15px; padding: 10px; border-left: 4px solid #dc2626; background: #fef2f2;">
                  <strong>${a.title}</strong><br>
                  <em>${a.summary}</em><br>
                  <a href="${a.sourceUrl}" style="color: #dc2626; font-size: 0.9em;">View Original Source</a>
                </li>
              `).join('')}
            </ul>
          ` : ''}

          ${standardArticles.length > 0 ? `
            <h2 style="color: #2563eb;">🔵 NEW LEGISLATION & UPDATES</h2>
            <ul style="list-style-type: none; padding: 0;">
              ${standardArticles.map(a => `
                <li style="margin-bottom: 15px; padding: 10px; border-left: 4px solid #2563eb; background: #eff6ff;">
                  <strong>${a.title}</strong><br>
                  <em>${a.summary}</em><br>
                  <a href="${a.sourceUrl}" style="color: #2563eb; font-size: 0.9em;">View Original Source</a>
                </li>
              `).join('')}
            </ul>
          ` : ''}
          
          <p style="font-size: 0.8em; color: #6b7280; margin-top: 30px;">
            You are receiving this because you are a Premium Graccount subscriber.<br>
            Configure your briefing settings in your dashboard.
          </p>
        </div>
      `;

      // 4. Dispatch Emails via Resend
      const emails = targetUsers.map(user => user.email);
      
      const response = await resend.emails.send({
        from: 'Graccount Briefing <briefing@graccount.com>',
        to: emails, // Use BCC in production or batch them to avoid exposing emails
        subject: `Graccount Daily Briefing - ${new Date().toLocaleDateString('el-GR')}`,
        html: htmlContent,
      });

      console.log(`✅ Daily Briefing sent to ${emails.length} users. Resend ID: ${response.data?.id}`);
    } catch (error) {
      console.error('❌ Error sending Daily Briefing:', error);
    }
  });
}
