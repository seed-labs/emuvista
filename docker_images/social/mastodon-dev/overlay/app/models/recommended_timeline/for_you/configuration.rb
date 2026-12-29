# frozen_string_literal: true

# EmuVista: the settings of one for_you variant, read from
# config/emuvista/for_you.yml (or the file that FOR_YOU_CONFIG names).
class RecommendedTimeline::ForYou::Configuration
  DEFAULT_PATH = 'config/emuvista/for_you.yml'
  ACTIONS = %w(like reblog reply author_reply profile_open status_context negative report).freeze
  MODELS = %w(heuristic logistic).freeze
  LOCK = Mutex.new

  class << self
    def path
      ENV['FOR_YOU_CONFIG'].presence || Rails.root.join(DEFAULT_PATH).to_s
    end

    def variant_names
      document.fetch('variants').keys
    end

    def for(name)
      variant = document.fetch('variants').fetch(name)
      new(name, document.fetch('default').deep_merge(variant || {}))
    end

    private

    # The parsed file, read again when its path or modification time changes.
    def document
      LOCK.synchronize do
        stamp = [path, File.mtime(path)]

        unless stamp == @stamp
          @document = YAML.safe_load_file(path, aliases: true)
          @stamp = stamp
        end

        @document
      end
    end
  end

  attr_reader :name, :settings

  def initialize(name, settings)
    @name = name
    @settings = settings
    validate!
  end

  def dig(*keys)
    settings.dig(*keys.map(&:to_s))
  end

  def window_days
    settings.fetch('window_days').to_f
  end

  def signal_days
    settings.fetch('signal_days').to_f
  end

  def source(name)
    settings.fetch('sources').fetch(name.to_s, {})
  end

  def filter(name)
    settings.fetch('filters', {})[name.to_s]
  end

  def rerank(name)
    settings.fetch('rerank').fetch(name.to_s)
  end

  def actions
    settings.fetch('actions')
  end

  def model
    settings.fetch('model', 'heuristic')
  end

  def session_size
    settings.dig('session', 'size').to_i
  end

  def session_ttl
    (settings.dig('session', 'ttl_minutes').to_f * 60).ceil
  end

  private

  def validate!
    raise ArgumentError, "for_you #{name}: model must be one of #{MODELS.join(', ')}" unless MODELS.include?(model)

    unknown = actions.keys - ACTIONS
    raise ArgumentError, "for_you #{name}: unknown actions #{unknown.join(', ')}" if unknown.any?

    actions.each do |action, spec|
      raise ArgumentError, "for_you #{name}: #{action} needs a numeric weight" unless spec['weight'].is_a?(Numeric)

      if model == 'heuristic'
        rate = spec['base_rate']
        raise ArgumentError, "for_you #{name}: #{action} needs a base_rate between 0 and 1" unless rate.is_a?(Numeric) && rate.positive? && rate < 1
      else
        raise ArgumentError, "for_you #{name}: #{action} needs a numeric bias" unless spec['bias'].is_a?(Numeric)
      end
    end
  end
end
