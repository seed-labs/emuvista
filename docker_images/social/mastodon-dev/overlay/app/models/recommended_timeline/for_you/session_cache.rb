# frozen_string_literal: true

# EmuVista: step 8 of the for_you pipeline. Keeps each ranked list in Redis
# for the session (the seed), so that its pages are cut from the same list:
# they neither repeat nor skip posts, even after new likes.
class RecommendedTimeline::ForYou::SessionCache
  include Redisable

  def initialize(strategy_name, account_id, seed, ttl:)
    @key = "emuvista:recommended:#{strategy_name}:#{account_id}:#{seed}"
    @ttl = ttl
  end

  # The cached list, or the block's list, which is then cached.
  def fetch
    cached = with_redis { |redis| redis.get(@key) }
    return JSON.parse(cached).map { |hash| RecommendedTimeline::ForYou::Candidate.from_cache(hash) } if cached

    candidates = yield
    with_redis { |redis| redis.setex(@key, @ttl, candidates.map(&:to_cache).to_json) }
    candidates
  end
end
