# frozen_string_literal: true

# EmuVista: steps 5 and 6 of the for_you pipeline. Predicts the probability
# of each action from a candidate's features, then sums the probabilities
# times the actions' weights, as X's heavy ranker does.
#
# Both models are logistic: P = 1 / (1 + exp(-(intercept + sum of
# coefficient * feature))). In the heuristic model the intercept comes from a
# base rate, logit(base_rate), so that for small probabilities P is about
# base_rate * exp(sum of coefficient * feature): the base rate times feature
# multipliers, without passing 1. The logistic model takes a trained bias.
class RecommendedTimeline::ForYou::Scorer
  attr_reader :actions, :model

  def self.from(configuration)
    new(actions: configuration.actions, model: configuration.model)
  end

  def self.logit(probability)
    Math.log(probability / (1.0 - probability))
  end

  def initialize(actions:, model: 'heuristic')
    @actions = actions
    @model = model
  end

  def apply(candidates)
    candidates.each do |candidate|
      candidate.probabilities = probabilities(candidate.features)
      candidate.score = score(candidate.probabilities)
    end
  end

  # action => probability
  def probabilities(features)
    actions.to_h do |action, spec|
      linear = spec.fetch('coefficients', {}).sum { |feature, coefficient| coefficient.to_f * features.fetch(feature.to_s, 0.0) }
      [action, (1.0 / (1.0 + Math.exp(-(intercept(spec) + linear)))).round(8)]
    end
  end

  def score(probabilities)
    actions.sum { |action, spec| spec.fetch('weight').to_f * probabilities.fetch(action) }.round(8)
  end

  private

  def intercept(spec)
    model == 'logistic' ? spec.fetch('bias').to_f : self.class.logit(spec.fetch('base_rate').to_f)
  end
end
