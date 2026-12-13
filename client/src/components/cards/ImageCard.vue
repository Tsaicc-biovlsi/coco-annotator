<template>
  <div class="col-sm-6 col-md-4 col-xl-3 col-xxl-2">
    <div
      class="card mb-4 shadow-sm image-card"
      :class="['status-' + (image.status || 'unlabeled'), { 'border-danger': annotated }]"
      @mouseover="hover = true"
      @mouseleave="hover = false"
    >
      <div class="cover" @click="openAnnotator">
        <v-lazy-image
          :src="imageUrl"
          :src-placeholder="loaderUrl"
          class="card-img-top"
          @error="imageError = true"
          style="width: 100%; display: block"
          :style="{'opacity': annotated ? 0.3 : 1}"
        />
        <span class="cover-status" :class="statusClass(image.status || 'unlabeled')">
          {{ $t('review.status.' + (image.status || 'unlabeled')) }}
        </span>
        <span v-if="hover && !annotated" class="cover-action">
          <i class="fa fa-pencil" /> {{ $t('imageCard.annotate') }}
        </span>
      </div>

      <b v-if="annotated" class="overlay-text text-center">
        {{ $t('imageCard.beingAnnotated', { users: image.annotating.join(', ') }) }}
      </b>

      <div class="card-body" style="width: 100%" :style="{'opacity': annotated ? 0.3 : 1}">
        <div class="row" style="width: 100%">
          <span
            :class="{ 'text-truncate': !hover }"
            style="width: 100%; float: left"
          >
            <strong class="card-title">
              {{ image.id }}. {{ image.file_name }}
            </strong>
          </span>

          <i
            class="card-text fa fa-ellipsis-v fa-x icon-more"
            :id="'dropdownImage' + image.id"
            data-bs-toggle="dropdown"
            aria-haspopup="true"
            aria-expanded="false"
            aria-hidden="true"
          />

          <div
            class="dropdown-menu"
            :aria-labelledby="'dropdownImage' + image.id"
          >
            <button
              class="btn dropdown-item"
              @click="onDeleteClick"
            >
              {{ $t('imageCard.delete') }}
            </button>
            <button class="btn dropdown-item" @click="openAnnotator">
              {{ $t('imageCard.annotate') }}
            </button>
            <button
              class="btn dropdown-item"
              @click="onDownloadClick"
            >
              {{ $t('imageCard.downloadImageCoco') }}
            </button>
          </div>
        </div>

        <div class="row">
          <p v-show="image.num_annotations > 0">
            {{ $t('imageCard.annotations', { n: image.num_annotations }, image.num_annotations) }}
          </p>
          <p v-show="image.annotated == true && image.num_annotations < 0">{{ $t('imageCard.annotated') }}</p>
          <p v-show="image.annotated == false">{{ $t('imageCard.noAnnotations') }}</p>
        </div>

        <div class="d-flex flex-wrap align-items-center gap-1 small">
          <span class="badge" :class="statusClass(image.status || 'unlabeled')" :title="image.review_note || ''">
            {{ $t('review.status.' + (image.status || 'unlabeled')) }}
          </span>
          <span v-if="image.ai" class="badge ai-badge" :title="$t('imageCard.aiHint')">
            <i class="fa fa-magic" /> AI
          </span>
          <span
            v-if="image.image_class != null && categoryMap[image.image_class]"
            class="badge"
            :style="{
              backgroundColor: categoryMap[image.image_class].color || 'var(--bs-primary)',
              color: textColorFor(categoryMap[image.image_class].color)
            }"
            :title="$t('imageClass.title')"
          >
            {{ categoryMap[image.image_class].name }}
          </span>
          <span v-if="image.assignee" class="text-muted text-truncate" :title="$t('review.assignee')">
            <i class="fa fa-user-o" /> {{ image.assignee }}
          </span>
        </div>

        <div class="row">
          <!--<span
            v-for="(category, index) in image.categories"
            :key="index"
            class="badge rounded-pill text-white category-badge"
            :style="{ 'background-color': category.color || 'var(--bs-primary)' }"
          >
            {{ category.name }}
          </span>-->
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import loaderImg from "@/assets/loader.gif";
import notFoundImageImg from "@/assets/404-image.png";
import axios from "axios";
import { statusClass } from "@/components/annotator/ReviewBar.vue";
import { textColorFor } from "@/libs/colors";

export default {
  name: "ImageCard",
  props: {
    image: {
      type: Object,
      required: true
    },
    /** { [category id]: { name, color } } for the whole-image class badge */
    categoryMap: {
      type: Object,
      default: () => ({})
    }
  },
  data() {
    return {
      hover: false,
      showAnnotations: true,
      loaderUrl: loaderImg,
      imageError: false
    };
  },
  methods: {
    statusClass,
    textColorFor,
    downloadURI(uri, exportName) {
      let link = document.createElement("a");
      link.href = uri;
      link.download = exportName;
      document.body.appendChild(link);
      link.click();
      link.remove();
    },
    openAnnotator() {
      this.$router.push({
        name: "annotate",
        params: { identifier: this.image.id }
      });
    },
    onDownloadClick() {
      this.downloadURI(
        "/api/image/" + this.image.id + "?asAttachment=true",
        this.image.file_name
      );

      axios.get("/api/image/" + this.image.id + "/coco").then(reponse => {
        let dataStr =
          "data:text/json;charset=utf-8," +
          encodeURIComponent(JSON.stringify(reponse.data));
        this.downloadURI(
          dataStr,
          this.image.file_name.replace(/\.[^/.]+$/, "") + ".json"
        );
      });
    },
    onDeleteClick() {
      axios.delete("/api/image/" + this.image.id).then(() => {
        this.$parent.updatePage();
      });
    }
  },
  computed: {
    imageUrl() {
      // the file is missing on the server (deleted or moved on disk)
      if (this.imageError) return notFoundImageImg;
      let d = new Date();
      if (this.showAnnotations) {
        return `/api/image/${
          this.image.id
        }?width=250&thumbnail=true&dummy=${d.getTime()}`;
      } else {
        return "/api/image/" + this.image.id + "?width=250";
      }
    },
    annotated() {
      if (!this.image.annotating) return 0;
      return this.image.annotating.length > 0;
    }
  }
};
</script>

<style scoped>
.card-img-overlay {
  padding: 0;
}

.overlay-text {
  position: absolute;
  padding: 10px;
  top: 30px;
  width: 100%;
}

.image-card {
  position: relative;
  overflow: hidden;
  border: 1px solid var(--ca-border);
  border-top: 3px solid var(--ca-border-strong);
  border-radius: var(--ca-radius);
  background-color: var(--ca-panel);
  transition: transform 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease;
}
.image-card:hover {
  transform: translateY(-3px);
  box-shadow: 0 10px 28px rgba(0, 0, 0, 0.45);
}
.image-card.status-approved { border-top-color: #2fbf71; }
.image-card.status-labeled { border-top-color: #f5b83d; }
.image-card.status-rejected { border-top-color: #e5534b; }
.image-card.status-unlabeled { border-top-color: var(--ca-border-strong); }
.image-card:hover { border-left-color: var(--ca-primary); border-right-color: var(--ca-primary); border-bottom-color: var(--ca-primary); }
.cover {
  position: relative;
  cursor: pointer;
}
.cover .card-img-top {
  height: 150px;
  object-fit: cover;
}
.cover-status {
  position: absolute;
  top: 8px;
  left: 8px;
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 0.72rem;
  font-weight: 700;
  pointer-events: none;
}
.cover-action {
  position: absolute;
  left: 50%;
  bottom: 10px;
  transform: translateX(-50%);
  padding: 5px 14px;
  border-radius: 999px;
  background-color: var(--ca-primary);
  color: #fff;
  font-size: 0.8rem;
  font-weight: 650;
  white-space: nowrap;
  pointer-events: none;
  box-shadow: 0 6px 18px rgba(0, 0, 0, 0.45);
}
.card-body {
  margin: 0;
  padding: 10px 14px 12px;
}
.card-title {
  font-size: 0.92rem;
}

p {
  margin: 0;
  padding: 0 0 3px 0;
}

.list-group-item {
  height: 21px;
  font-size: 13px;
  padding: 2px;
  background-color: var(--ca-panel);
}
.icon-more {
  position: absolute;
  right: 5px;
  padding: 3px 10px;
  float: right;
  color: var(--ca-text-muted);
  cursor: pointer;
  opacity: 0;
  transition: opacity 0.15s ease;
}
.image-card:hover .icon-more {
  opacity: 1;
}
.icon-more:hover {
  color: var(--ca-text);
}
.ai-badge {
  background: rgba(111,66,193,.28);
  color: #c4a6ff;
}
.category-badge {
  float: left;
  margin: 0 2px 5px 0;
}
</style>
