# frozen_string_literal: true

# EmuVista: a post that the for_you pipeline considers, and what it learns
# about it. Ranked lists are cached and logged with the fields of #to_cache.
RecommendedTimeline::ForYou::Candidate = Struct.new(
  :status_id, :author_id, :created_at,
  :favourites_count, :reblogs_count, :replies_count,
  :sources, # names of the sources that found it, plus explore or backfill
  :source_scores, # source name => its score for the post
  :in_network, :social_proof_count, :author_impressions,
  :features, :probabilities, :score, :rank_score,
  keyword_init: true
) do
  def self.from_cache(hash)
    new(status_id: hash['id'], author_id: hash['a'], sources: hash['src'], in_network: hash['in'],
        score: hash['s'], rank_score: hash['r'], features: hash['x'], probabilities: hash['p'])
  end

  def to_cache
    { 'id' => status_id, 'a' => author_id, 'src' => sources, 'in' => in_network,
      's' => score, 'r' => rank_score, 'x' => features, 'p' => probabilities }
  end

  # What the impression log records about it.
  def log_details
    { sources: sources, in_network: in_network, score: score, rank_score: rank_score,
      features: features, probabilities: probabilities }
  end
end
