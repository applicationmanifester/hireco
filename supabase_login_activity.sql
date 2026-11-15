CREATE TABLE IF NOT EXISTS public.users (
    id BIGSERIAL PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT DEFAULT '',
    full_name TEXT DEFAULT '',
    role TEXT DEFAULT 'jobseeker',
    avatar_url TEXT DEFAULT '',
    provider TEXT DEFAULT 'email',
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    last_login_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.login_activity (
    id BIGSERIAL PRIMARY KEY,
    user_id TEXT DEFAULT '',
    email TEXT NOT NULL,
    login_type TEXT NOT NULL DEFAULT 'user',
    ip_address TEXT DEFAULT '',
    user_agent TEXT DEFAULT '',
    logged_at TIMESTAMPTZ DEFAULT NOW()
);

ALTER TABLE public.login_activity ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'login_activity' AND policyname = 'Public read login_activity') THEN
        CREATE POLICY "Public read login_activity" ON public.login_activity FOR SELECT USING (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'login_activity' AND policyname = 'Public insert login_activity') THEN
        CREATE POLICY "Public insert login_activity" ON public.login_activity FOR INSERT WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'users' AND policyname = 'Public read users') THEN
        CREATE POLICY "Public read users" ON public.users FOR SELECT USING (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'users' AND policyname = 'Public insert users') THEN
        CREATE POLICY "Public insert users" ON public.users FOR INSERT WITH CHECK (true);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'users' AND policyname = 'Public update users') THEN
        CREATE POLICY "Public update users" ON public.users FOR UPDATE USING (true);
    END IF;
END $$;
