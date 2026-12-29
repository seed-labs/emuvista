# frozen_string_literal: true

# EmuVista: baseline strategy that returns the candidate posts in random order.
# The order comes from a seed, so pages requested with the same seed neither
# repeat nor skip posts. Without a seed, a new one is chosen per request.
class RecommendedTimeline::RandomStrategy < RecommendedTimeline::BaseStrategy
  def initialize(account, seed: nil, **options)
    super(account, seed: seed.presence || SecureRandom.hex(8), **options)
  end

  def statuses(limit:, offset: 0)
    candidates
      .reorder(Arel.sql(Status.sanitize_sql_array(['md5(statuses.id::text || ?), statuses.id', seed])))
      .offset(offset)
      .limit(limit)
  end
end
