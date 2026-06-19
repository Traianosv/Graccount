import Stripe from 'stripe';
import { prisma } from '../lib/prisma.js';
import { config } from '../config/env.js';

export const stripe = new Stripe(config.STRIPE_SECRET_KEY || 'sk_test_123', {
  apiVersion: '2025-01-27.acacia',
});

// Hardcoded for demonstration, would come from env or Stripe dashboard
const TIER_PRICES = {
  STANDARD: 'price_standard_123',
  ENTERPRISE: 'price_enterprise_456',
};

export async function createCheckoutSession(tenantId: string, tier: 'STANDARD' | 'ENTERPRISE', successUrl: string, cancelUrl: string) {
  const tenant = await prisma.tenant.findUnique({ where: { id: tenantId }, include: { subscriptions: true } });
  if (!tenant) throw new Error('Tenant not found');

  let stripeCustomerId = tenant.subscriptions[0]?.stripeCustomerId;
  
  if (!stripeCustomerId) {
    const customer = await stripe.customers.create({
      metadata: { tenantId },
      name: tenant.name,
    });
    stripeCustomerId = customer.id;
    
    // Create an initial FREE subscription record if none exists
    if (tenant.subscriptions.length === 0) {
      await prisma.subscription.create({
        data: {
          tenantId,
          stripeCustomerId,
          tier: 'FREE',
          status: 'ACTIVE',
        }
      });
    }
  }

  const priceId = TIER_PRICES[tier];

  const session = await stripe.checkout.sessions.create({
    customer: stripeCustomerId,
    payment_method_types: ['card'],
    line_items: [{ price: priceId, quantity: 1 }],
    mode: 'subscription',
    success_url: successUrl,
    cancel_url: cancelUrl,
    metadata: { tenantId, tier },
  });

  return session.url;
}

export async function handleStripeWebhook(body: Buffer, signature: string) {
  const event = stripe.webhooks.constructEvent(body, signature, config.STRIPE_WEBHOOK_SECRET || 'whsec_test');

  switch (event.type) {
    case 'customer.subscription.created':
    case 'customer.subscription.updated': {
      const sub = event.data.object as Stripe.Subscription;
      const stripeCustomerId = sub.customer as string;
      const priceId = sub.items.data[0].price.id;
      
      let tier: 'FREE' | 'STANDARD' | 'ENTERPRISE' = 'FREE';
      let seats = 1;

      if (priceId === TIER_PRICES.STANDARD) { tier = 'STANDARD'; seats = 1; }
      else if (priceId === TIER_PRICES.ENTERPRISE) { tier = 'ENTERPRISE'; seats = 5; }

      await prisma.subscription.upsert({
        where: { stripeSubscriptionId: sub.id },
        create: {
          stripeCustomerId,
          stripeSubscriptionId: sub.id,
          stripePriceId: priceId,
          tier,
          seats,
          status: sub.status.toUpperCase() as any,
          currentPeriodStart: new Date(sub.current_period_start * 1000),
          currentPeriodEnd: new Date(sub.current_period_end * 1000),
          cancelAtPeriodEnd: sub.cancel_at_period_end,
          tenantId: sub.metadata.tenantId || (await getTenantIdByCustomer(stripeCustomerId)),
        },
        update: {
          tier,
          seats,
          stripePriceId: priceId,
          status: sub.status.toUpperCase() as any,
          currentPeriodStart: new Date(sub.current_period_start * 1000),
          currentPeriodEnd: new Date(sub.current_period_end * 1000),
          cancelAtPeriodEnd: sub.cancel_at_period_end,
        }
      });
      break;
    }
    case 'customer.subscription.deleted': {
      const sub = event.data.object as Stripe.Subscription;
      await prisma.subscription.update({
        where: { stripeSubscriptionId: sub.id },
        data: { status: 'CANCELED', tier: 'FREE' }
      });
      break;
    }
  }
}

async function getTenantIdByCustomer(stripeCustomerId: string): Promise<string> {
  const sub = await prisma.subscription.findUnique({ where: { stripeCustomerId } });
  if (!sub) throw new Error('Customer mapping not found');
  return sub.tenantId;
}
