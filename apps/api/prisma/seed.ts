/**
 * Graccount — Database Seed Script
 *
 * Creates:
 * 1. Test Firm tenant
 * 2. System Admin user (linked to tenant)
 * 3. 4 core categories from PRD §4.2 (Tax, Labor/Insurance, Company Law, Subsidies/Vouchers)
 * 4. A FREE-tier subscription placeholder
 *
 * Uses upsert throughout — safe to run multiple times.
 *
 * Usage: npx tsx prisma/seed.ts
 */

import { PrismaClient } from '@prisma/client';
import { scryptSync, randomBytes } from 'node:crypto';

const prisma = new PrismaClient();

function hashPassword(password: string): string {
  const salt = randomBytes(16).toString('hex');
  const derivedKey = scryptSync(password, salt, 64);
  return `scrypt:${salt}:${derivedKey.toString('hex')}`;
}

async function main() {
  console.log('🌱 Seeding Graccount database...\n');
  const demoPassword = process.env.SEED_ADMIN_PASSWORD || 'admin123456';

  // ─── 1. Tenant ──────────────────────────────────────────
  const tenant = await prisma.tenant.upsert({
    where: { slug: 'test-firm' },
    update: {},
    create: {
      name: 'Test Firm',
      slug: 'test-firm',
      maxSeats: 5,
    },
  });
  console.log(`✅ Tenant: "${tenant.name}" (${tenant.id})`);

  // ─── 2. System Admin User ──────────────────────────────
  const admin = await prisma.user.upsert({
    where: { email: 'admin@graccount.gr' },
    update: {
      firstName: 'System',
      lastName: 'Admin',
      role: 'OWNER',
      emailVerified: true,
      hashedPassword: hashPassword(demoPassword),
      tenantId: tenant.id,
    },
    create: {
      email: 'admin@graccount.gr',
      firstName: 'System',
      lastName: 'Admin',
      role: 'OWNER',
      emailVerified: true,
      hashedPassword: hashPassword(demoPassword),
      tenantId: tenant.id,
    },
  });
  console.log(`✅ Admin: "${admin.firstName} ${admin.lastName}" <${admin.email}>`);
  console.log(`✅ Admin password: ${demoPassword}`);

  // ─── 3. Core Categories (PRD §4.2) ────────────────────
  const categories = [
    {
      name: 'Tax',
      slug: 'tax',
      color: '#EF4444', // Red — mandatory/deadlines (PRD §6)
    },
    {
      name: 'Labor/Insurance',
      slug: 'labor-insurance',
      color: '#3B82F6', // Blue — legislative changes (PRD §6)
    },
    {
      name: 'Company Law',
      slug: 'company-law',
      color: '#3B82F6', // Blue — legislative changes
    },
    {
      name: 'Subsidies/Vouchers',
      slug: 'subsidies-vouchers',
      color: '#22C55E', // Green — benefits/vouchers (PRD §6)
    },
  ];

  for (const cat of categories) {
    const result = await prisma.category.upsert({
      where: { slug: cat.slug },
      update: { name: cat.name, color: cat.color },
      create: cat,
    });
    console.log(`✅ Category: "${result.name}" (${result.slug}) — ${result.color}`);
  }

  // ─── 4. Free-tier Subscription (so tenant can operate) ─
  const subscription = await prisma.subscription.upsert({
    where: { stripeCustomerId: 'cus_test_firm_seed' },
    update: {},
    create: {
      stripeCustomerId: 'cus_test_firm_seed',
      tier: 'FREE',
      status: 'ACTIVE',
      seats: 1,
      tenantId: tenant.id,
    },
  });
  console.log(`✅ Subscription: ${subscription.tier} (${subscription.status})`);

  // ─── 5. Briefing Preference (defaults for admin) ──────
  await prisma.briefingPreference.upsert({
    where: { userId: admin.id },
    update: {},
    create: {
      userId: admin.id,
      enabled: true,
      sendAt: '07:00',
      timezone: 'Europe/Athens',
      categories: ['tax', 'labor-insurance', 'company-law', 'subsidies-vouchers'],
    },
  });
  console.log(`✅ Briefing preference set for admin (07:00 Europe/Athens)\n`);

  // ─── 6. Sample Articles (PRD §4.1 Data Acquisition) ─────────
  const articles = [
    {
      title: 'Παράταση υποβολής Ε9 έως 15 Μαΐου 2026',
      summary: 'Νέα παράταση για την υποβολή της δήλωσης περιουσιακής κατάστασης',
      body: 'Με απόφαση της ΑΑΔΕ παρατείνεται η προθεσμία υποβολής του Ε9...',
      source: 'TAXHEAVEN' as const,
      priority: 'URGENT' as const,
      status: 'PROCESSED' as const,
    },
    {
      title: 'Αλλαγές στον ΦΠΑ για τις επιχειρήσεις hospitality',
      summary: 'Τροποποίηση συντελεστών ΦΠΑ για ξενοδοχειακές μονάδες',
      body: 'Από 1ης Ιουνίου 2026 ισχύουν νέοι συντελεστές ΦΠΑ...',
      source: 'DIAVGEIA' as const,
      priority: 'STRUCTURAL' as const,
      status: 'PROCESSED' as const,
    },
    {
      title: 'Επιδότηση ενεργειακής αναβάθμισης μικρών επιχειρήσεων',
      summary: 'Νέο πρόγραμμα ΕΣΠΑ για ενεργειακή αναβάθμιση',
      body: 'Διαθέσιμο πρόγραμμα επιδότησης για ενεργειακή αναβάθμιση...',
      source: 'MITOS' as const,
      priority: 'INFORMATIONAL' as const,
      status: 'PROCESSED' as const,
    },
  ];

  for (const article of articles) {
    const created = await prisma.article.create({
      data: {
        externalId: `seed_${article.title.substring(0, 20).replace(/\s+/g, '_')}`,
        title: article.title,
        summary: article.summary,
        body: article.body,
        sourceUrl: `https://example.gov/${article.source.toLowerCase()}`,
        source: article.source,
        priority: article.priority,
        status: article.status,
        publishedAt: new Date(),
        scrapedAt: new Date(),
        processedAt: new Date(),
      },
    });
    console.log(`✅ Article: "${created.title.substring(0, 40)}..."`);
  }

  // ─── 7. Sample Deadlines (PRD §4.3 Unified Calendar) ───────
  const deadlines = [
    {
      title: 'Υποβολή Ε9',
      description: 'Δήλωση περιουσιακής κατάστασης έτους 2026',
      type: 'TAX_FILING' as const,
      priority: 'CRITICAL' as const,
      dueDate: new Date('2026-05-15'),
    },
    {
      title: 'Περιοδική δήλωση ΦΠΑ',
      description: 'Υποβολή περιοδικής δήλωσης ΦΠΑ περιόδου Απριλίου',
      type: 'VAT_RETURN' as const,
      priority: 'HIGH' as const,
      dueDate: new Date('2026-05-20'),
    },
    {
      title: 'Ασφαλιστικές εισφορές',
      description: 'Καταβολή ασφαλιστικών εισφορών Μαΐου',
      type: 'SOCIAL_SECURITY' as const,
      priority: 'MEDIUM' as const,
      dueDate: new Date('2026-05-25'),
    },
  ];

  for (const deadline of deadlines) {
    const created = await prisma.deadline.create({
      data: {
        tenantId: tenant.id,
        title: deadline.title,
        description: deadline.description,
        type: deadline.type,
        priority: deadline.priority,
        dueDate: deadline.dueDate,
      },
    });
    console.log(`✅ Deadline: "${created.title}" due ${deadline.dueDate.toLocaleDateString('el-GR')}`);
  }

  // ─── 8. Sample Client Profiles (PRD §4.3 Client Filtering) ───
  const clients = [
    { companyName: 'Αλφα Εστιατόριο', vatNumber: '123456789', legalForm: 'ΟΕ', industry: 'HORECA' },
    { companyName: 'Βήτα Super Market', vatNumber: '987654321', legalForm: 'ΑΕ', industry: 'RETAIL' },
    { companyName: 'Γάμα Υγεία Κλινική', vatNumber: '456789123', legalForm: 'ΑΕ', industry: 'HEALTH' },
  ];

  for (const client of clients) {
    await prisma.clientProfile.create({
      data: {
        tenantId: tenant.id,
        ...client,
        isActive: true,
      },
    });
    console.log(`✅ Client: "${client.companyName}" (${client.industry})`);
  }

  console.log('─'.repeat(50));
  console.log('🎉 Seed complete! Summary:');
  console.log(`   Tenant:       ${tenant.name} (slug: ${tenant.slug})`);
  console.log(`   Admin:        ${admin.email} (role: ${admin.role})`);
  console.log(`   Categories:   ${categories.length}`);
  console.log(`   Subscription: ${subscription.tier}`);
  console.log(`   Articles:     ${articles.length}`);
  console.log(`   Deadlines:    ${deadlines.length}`);
  console.log(`   Clients:      ${clients.length}`);
  console.log('─'.repeat(50));
}

main()
  .catch((e) => {
    console.error('❌ Seed failed:', e);
    process.exit(1);
  })
  .finally(async () => {
    await prisma.$disconnect();
  });
