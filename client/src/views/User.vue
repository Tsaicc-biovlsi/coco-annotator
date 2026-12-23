<template>
  <div>
    <div style="padding-top: 55px" />
    <div
      class="album py-4 bg-light user-page"
      style="overflow: auto; height: calc(var(--vh) - 55px)"
    >
      <div class="container" style="max-width: 640px">
        <div class="ca-page-head"><h3 class="mb-1"><i class="fa fa-user-circle-o" /> {{ $t('user.hello', { name: displayName }) }}</h3></div>
        <div class="card shadow-sm p-4" style="text-align: left">
          <h5 class="mb-3">{{ $t('user.changePassword') }}</h5>
          <form>
            <div class="mb-3">
              <label>{{ $t('user.currentPassword') }}</label>
              <input
                v-model="changePassword.password"
                type="password"
                class="form-control"
                required
              />
            </div>
            <div class="mb-3">
              <label>{{ $t('user.newPassword') }}</label>
              <input
                v-model="changePassword.new_password"
                :class="inputPasswordClasses(changePassword.new_password)"
                type="password"
                class="form-control"
                required
              />
              <div class="form-text">{{ $t('common.passwordRule', { n: passwordMinLength }) }}</div>
            </div>
            <div class="mb-3">
              <label>{{ $t('user.confirmPassword') }}</label>
              <input
                v-model="changePassword.confirm_password"
                :class="{
                  'is-valid':
                    changePassword.confirm_password.length > 0 &&
                    changePassword.confirm_password ===
                      changePassword.new_password
                }"
                type="password"
                class="form-control"
              />
            </div>
            <button
              type="submit"
              class="btn btn-primary w-100"
              @click.prevent="changeUserPassword"
            >
              {{ $t('user.submit') }}
            </button>
          </form>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import axios from "axios";
import toastrs from "@/mixins/toastrs";
import { mapMutations } from "vuex";

export default {
  name: "AdminPanel",
  mixins: [toastrs],
  data() {
    return {
      changePassword: {
        password: "",
        new_password: "",
        confirm_password: ""
      }
    };
  },
  methods: {
    ...mapMutations(["addProcess", "removeProcess"]),
    changeUserPassword() {
      if (!this.validPassword(this.changePassword.new_password)) return;
      if (this.changePassword.password.length === 0) return;

      axios
        .post("/api/user/password", { ...this.changePassword })
        .then(() => {
          this.axiosReqestSuccess(
            "Changing Password",
            "Password has been changed"
          );
        })
        .catch(error => {
          const data = (error.response && error.response.data) || {};
          this.axiosReqestError(
            "Changing Password",
            data.code === "too_short" ? this.$t("common.passwordRule", { n: data.min_length || this.passwordMinLength })
              : data.message || String(error)
          );
        });
    },
    validPassword(password) {
      return password.length >= this.passwordMinLength;
    },
    inputPasswordClasses(password) {
      let isValid = this.validPassword(password);

      return {
        "is-invalid": !isValid && password.length != 0,
        "is-valid": isValid
      };
    }
  },
  computed: {
    user() {
      return this.$store.state.user.user;
    },
    passwordMinLength() {
      return this.$store.state.info.passwordMinLength;
    },
    displayName() {
      if (this.user == null) return "";
      if (!this.user.name) return this.user.username;

      return this.user.name;
    }
  },
  watch: {
    limit: "updatePage"
  },
  created() {}
};
</script>

<style scoped>
.remove-top-border {
  border: none !important;
}

.fa {
  margin: 0;
  padding: 2px;
}

.edit-icon:hover {
  color: green;
}

.delete-icon:hover {
  color: red;
}
</style>
