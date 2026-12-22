-- ============================================================================
-- NovelCraft — 1인용 웹소설 창작·노벨피아 투고 보조 플랫폼
-- Supabase (PostgreSQL) Schema + Row Level Security (RLS) + Seed Data
-- ============================================================================

-- 1. 작품 테이블 (novels)
CREATE TABLE IF NOT EXISTS public.novels (
    id BIGSERIAL PRIMARY KEY,
    title TEXT NOT NULL,
    genre TEXT NOT NULL DEFAULT '판타지',
    synopsis TEXT DEFAULT '',
    author_email TEXT NOT NULL DEFAULT 'rkdfhr1217@gmail.com',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 1-B. 소목차 테이블 (subchapters)
CREATE TABLE IF NOT EXISTS public.subchapters (
    id BIGSERIAL PRIMARY KEY,
    novel_id BIGINT NOT NULL REFERENCES public.novels(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. 회차 테이블 (episodes)
CREATE TABLE IF NOT EXISTS public.episodes (
    id BIGSERIAL PRIMARY KEY,
    novel_id BIGINT NOT NULL REFERENCES public.novels(id) ON DELETE CASCADE,
    subchapter_id BIGINT REFERENCES public.subchapters(id) ON DELETE CASCADE,
    episode_no INTEGER NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    summary TEXT DEFAULT '',
    char_count_with_spaces INTEGER NOT NULL DEFAULT 0,
    char_count_no_spaces INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'draft', -- draft | completed | published
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. 설정 위키 엔티티 테이블 (entities: 인물/세력/상태창·스킬/지명)
CREATE TABLE IF NOT EXISTS public.entities (
    id BIGSERIAL PRIMARY KEY,
    novel_id BIGINT NOT NULL REFERENCES public.novels(id) ON DELETE CASCADE,
    category TEXT NOT NULL CHECK (category IN ('세계관', '인물', '세력', '상태창/스킬', '지명')),
    name TEXT NOT NULL,
    subtitle TEXT DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    attributes JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 4. 인물/세력 간 관계 테이블 (relations)
CREATE TABLE IF NOT EXISTS public.relations (
    id BIGSERIAL PRIMARY KEY,
    novel_id BIGINT NOT NULL REFERENCES public.novels(id) ON DELETE CASCADE,
    source_entity_id BIGINT NOT NULL REFERENCES public.entities(id) ON DELETE CASCADE,
    target_entity_id BIGINT NOT NULL REFERENCES public.entities(id) ON DELETE CASCADE,
    relation_type TEXT NOT NULL,
    description TEXT DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 5. 사건 연표 / 타임라인 테이블 (timeline_events)
CREATE TABLE IF NOT EXISTS public.timeline_events (
    id BIGSERIAL PRIMARY KEY,
    novel_id BIGINT NOT NULL REFERENCES public.novels(id) ON DELETE CASCADE,
    episode_ref TEXT DEFAULT '',
    era_label TEXT DEFAULT '',
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 5-B. 회차 로그 테이블 (episode_logs: 연재 시작 후 소목차별 회차 로그)
CREATE TABLE IF NOT EXISTS public.episode_logs (
    id BIGSERIAL PRIMARY KEY,
    novel_id BIGINT NOT NULL REFERENCES public.novels(id) ON DELETE CASCADE,
    subchapter_id BIGINT NOT NULL REFERENCES public.subchapters(id) ON DELETE CASCADE,
    episode_label TEXT NOT NULL DEFAULT '',
    log_date TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 6. AI 호출 및 가드레일 로그 테이블 (ai_logs)
CREATE TABLE IF NOT EXISTS public.ai_logs (
    id BIGSERIAL PRIMARY KEY,
    novel_id BIGINT REFERENCES public.novels(id) ON DELETE SET NULL,
    action_type TEXT NOT NULL, -- suggest | consistency_check | chat
    prompt_preview TEXT NOT NULL DEFAULT '',
    response_preview TEXT NOT NULL DEFAULT '',
    guardrail_triggered BOOLEAN NOT NULL DEFAULT FALSE,
    context_entity_count INTEGER NOT NULL DEFAULT 0,
    latency_ms NUMERIC(10, 2) NOT NULL DEFAULT 0,
    user_email TEXT DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- Row Level Security (RLS) 활성화 및 기본 정책
-- ============================================================================
ALTER TABLE public.novels ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.subchapters ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.episodes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.entities ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.relations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.timeline_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.episode_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ai_logs ENABLE ROW LEVEL SECURITY;

DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY['novels', 'subchapters', 'episodes', 'entities', 'relations', 'timeline_events', 'episode_logs'] LOOP
        IF NOT EXISTS (
            SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = tbl AND policyname = 'novelcraft_public_read_' || tbl
        ) THEN
            EXECUTE format('CREATE POLICY %I ON public.%I FOR SELECT USING (true);', 'novelcraft_public_read_' || tbl, tbl);
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = tbl AND policyname = 'novelcraft_service_write_' || tbl
        ) THEN
            EXECUTE format('CREATE POLICY %I ON public.%I FOR ALL USING (auth.role() = ''service_role'') WITH CHECK (auth.role() = ''service_role'');', 'novelcraft_service_write_' || tbl, tbl);
        END IF;
    END LOOP;

    -- ai_logs: 서비스 롤(백엔드 서버)만 읽기/쓰기 가능 (일반 공개 차단)
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = 'ai_logs' AND policyname = 'novelcraft_admin_only_ai_logs'
    ) THEN
        CREATE POLICY novelcraft_admin_only_ai_logs
        ON public.ai_logs FOR ALL
        USING (auth.role() = 'service_role')
        WITH CHECK (auth.role() = 'service_role');
    END IF;
END $$;
