# frozen_string_literal: true

# EmuVista: step 7 of the for_you pipeline. Orders the scored candidates:
# out-of-network posts are discounted and new authors boosted, then the list
# is filled one place at a time with the best remaining post, where an
# author's k-th post (k from 0) counts score * ((1 - floor) * decay ** k +
# floor), as in X's author diversity scorer. Optionally, a share of the places
# goes to in-network posts, and a share to the best remaining post of a random
# author (exploration).
class RecommendedTimeline::ForYou::Reranker
  def self.from(configuration, random:)
    new(author_decay: configuration.rerank(:author_decay), author_floor: configuration.rerank(:author_floor),
        out_of_network_factor: configuration.rerank(:out_of_network_factor),
        in_network_ratio: configuration.rerank(:in_network_ratio),
        new_author_impressions: configuration.rerank(:new_author_impressions),
        new_author_boost: configuration.rerank(:new_author_boost),
        exploration_rate: configuration.rerank(:exploration_rate),
        size: configuration.session_size, random: random)
  end

  def initialize(author_decay:, author_floor:, out_of_network_factor:, in_network_ratio:,
                 new_author_impressions:, new_author_boost:, exploration_rate:, size:, random: Random.new)
    @author_decay = author_decay.to_f
    @author_floor = author_floor.to_f
    @out_of_network_factor = out_of_network_factor.to_f
    @in_network_ratio = in_network_ratio&.to_f
    @new_author_impressions = new_author_impressions.to_i
    @new_author_boost = new_author_boost.to_f
    @exploration_rate = exploration_rate.to_f
    @size = size.to_i
    @random = random
  end

  # A multiplier below 1 lowers a score: it scales a positive score down and
  # a negative one further below zero.
  def self.adjust(score, factor)
    score >= 0 ? score * factor : score / factor
  end

  def rerank(candidates, limit: @size)
    # author id => [candidate, adjusted score] pairs, best first
    queues = candidates.map { |candidate| [candidate, base_score(candidate)] }
                       .group_by { |candidate, _| candidate.author_id }
                       .transform_values { |pairs| pairs.sort_by { |candidate, score| [-score, -candidate.status_id] } }
    picked = Hash.new(0) # author id => posts already placed
    in_network_count = 0
    ranked = []

    while ranked.size < limit && queues.any?
      in_network = wanted_group(queues, ranked.size, in_network_count)
      authors = queues.keys.select { |author_id| in_network.nil? || queues[author_id].first[0].in_network == in_network }
      explore = @exploration_rate.positive? && @random.rand < @exploration_rate
      author_id, score = explore ? random_choice(authors, queues) : best_choice(authors, queues, picked)

      candidate, = queues[author_id].shift
      queues.delete(author_id) if queues[author_id].empty?
      candidate.rank_score = self.class.adjust(score, diversity(picked[author_id])).round(8)
      candidate.sources = candidate.sources + ['explore'] if explore
      picked[author_id] += 1
      in_network_count += 1 if candidate.in_network
      ranked << candidate
    end

    ranked
  end

  private

  def base_score(candidate)
    score = candidate.score
    score = self.class.adjust(score, @out_of_network_factor) unless candidate.in_network
    score = self.class.adjust(score, @new_author_boost) if candidate.author_impressions.to_i < @new_author_impressions
    score
  end

  def diversity(already_placed)
    ((1 - @author_floor) * (@author_decay**already_placed)) + @author_floor
  end

  # true or false to take an in-network or out-of-network post for the next
  # place, or nil for either.
  def wanted_group(queues, position, in_network_count)
    return nil if @in_network_ratio.nil?

    available = queues.values.map { |pairs| pairs.first[0].in_network }.uniq
    return nil if available.size < 2

    in_network_count < @in_network_ratio * (position + 1)
  end

  def best_choice(authors, queues, picked)
    best = authors.max_by do |author_id|
      candidate, score = queues[author_id].first
      [self.class.adjust(score, diversity(picked[author_id])), candidate.status_id]
    end
    [best, queues[best].first[1]]
  end

  def random_choice(authors, queues)
    author_id = authors.sample(random: @random)
    [author_id, queues[author_id].first[1]]
  end
end
