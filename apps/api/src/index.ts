import Fastify from 'fastify';
import cors from '@fastify/cors';
import rateLimit from '@fastify/rate-limit';
import fastifyJwt from '@fastify/jwt';
import { config } from './config/env.js';

import { authRoutes } from './routes/auth.js';
import { articleRoutes } from './routes/articles.js';
import { deadlineRoutes } from './routes/deadlines.js';
import { clientRoutes } from './routes/clients.js';
import { searchRoutes } from './routes/search.js';
import { subscriptionRoutes } from './routes/subscriptions.js';
import { dashboardRoutes } from './routes/dashboard.js';

const app = Fastify({
  logger: {
    level: config.NODE_ENV === 'production' ? 'info' : 'debug',
  },
});

// ─── Plugins ──────────────────────────────────────────────
await app.register(cors, { origin: true });
await app.register(rateLimit, { max: 100, timeWindow: '1 minute' });

// JWT for authentication
await app.register(fastifyJwt, {
  secret: config.JWT_SECRET,
  sign: {
    expiresIn: '7d',
  },
});

// Auth hook for protected routes
app.addHook('onRequest', async (request, reply) => {
  const publicPaths = ['/health', '/api/auth/register', '/api/auth/login', '/api/subscriptions/webhook'];
  if (publicPaths.includes(request.url)) {
    return;
  }
  
  // Check for Bearer token
  const auth = request.headers.authorization;
  if (!auth?.startsWith('Bearer ')) {
    return reply.status(401).send({ success: false, error: 'Unauthorized' });
  }

  try {
    const decoded = await request.jwtVerify();
    request.user = decoded;
  } catch (err) {
    return reply.status(401).send({ success: false, error: 'Unauthorized' });
  }
});

// ─── Health Check ─────────────────────────────────────────
app.get('/health', async () => ({ 
  status: 'ok', 
  service: 'graccount-api', 
  timestamp: new Date().toISOString() 
}));

// ─── Public Routes (no auth required) ───────────────────
app.register(authRoutes, { prefix: '/api/auth' });
app.register(subscriptionRoutes, { prefix: '/api/subscriptions' }); // includes webhook

// ─── Protected Routes (auth required) ────────────────────
app.register(articleRoutes, { prefix: '/api/articles' });
app.register(deadlineRoutes, { prefix: '/api/deadlines' });
app.register(clientRoutes, { prefix: '/api/clients' });
app.register(searchRoutes, { prefix: '/api/search' });
app.register(dashboardRoutes, { prefix: '/api/dashboard' });

// ─── Start ────────────────────────────────────────────────
try {
  await app.listen({ port: config.PORT, host: config.HOST });
  app.log.info(`🚀 Graccount API running at http://${config.HOST}:${config.PORT}`);
} catch (err) {
  app.log.error(err);
  process.exit(1);
}

export default app;
